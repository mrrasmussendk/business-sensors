"""Compare complete, revisioned use snapshots per ICT arrangement."""
from dataclasses import dataclass

from business_sensors.core import Finding, Unavailable, sensor
from .supplier_signals import remember


@dataclass(frozen=True)
class SupplierReview(Finding):
    details: dict


def text(value, limit):
    return isinstance(value, str) and 0 < len(value.strip()) and len(value) <= limit


def snapshot(event, limit):
    revision = event.data.get("revision")
    rows = event.data.get("functions")
    if type(revision) is not int or revision < 1:
        raise Unavailable("Expected a positive integer revision")
    if not isinstance(rows, list) or len(rows) > limit or event.data.get("complete") is not True:
        raise Unavailable("Expected a complete function snapshot within the configured limit")
    functions = {}
    for row in rows:
        if (not isinstance(row, dict) or not text(row.get("id"), 80)
                or row["id"] in functions or not text(row.get("use"), 800)
                or row.get("classification") not in ("critical_or_important", "standard", "unknown")):
            raise Unavailable("Invalid or duplicate function")
        functions[row["id"]] = {k: row[k] for k in ("use", "classification")}
    return dict(revision=revision, event=event.id, functions=functions)


def analyze(ctx, judge, evidence, changes):
    try:
        reply = ctx.investigate(judge["question"], evidence)
        rows = reply.get("reviews")
        if set(reply) != {"reviews"} or not isinstance(rows, list) or len(rows) != len(changes):
            raise Unavailable("Incomplete model response")
        results = {}
        for row in rows:
            if (not isinstance(row, dict) or set(row) != {"id", "impact", "reason"}
                    or not text(row["id"], 80) or row["id"] not in changes or row["id"] in results
                    or row["impact"] not in ("material", "routine", "uncertain")
                    or not text(row["reason"], 500)):
                raise Unavailable("Invalid model evidence")
            results[row["id"]] = {"impact": row["impact"], "reason": row["reason"]}
        return results, "available"
    except Unavailable:
        # A failed judge must not suppress a deterministic gap or lose the snapshot.
        return {}, "unavailable"


def investigate_signal(event, ctx, doc):
    policy, output = doc["signals"], doc["output"]
    trigger = remember(event, ctx, policy, doc["input"]["max_functions"])
    if not trigger:
        return
    workflow, metric, context = trigger
    baseline = ctx.memory.get("approved", {})
    inventory = ctx.memory.get("observed", {})
    approved = baseline.get("functions", {}).get(workflow)
    actual = inventory.get("functions", {}).get(workflow)
    # Do not expose source IDs, actor keys, other functions or free-form telemetry.
    evidence = dict(workflow=workflow, approved=approved, observed=actual, trigger=metric,
                    metrics={key: {k: row[k] for k in ("occurred", "before", "after")}
                             for key, row in context.items()})
    answers, status = analyze(ctx, policy, evidence, {workflow})
    advice = answers.get(workflow)
    if actual and actual["classification"] == "critical_or_important" and actual != approved:
        basis, priority = "critical_gap", "critical_gap"
    elif not baseline:
        basis, priority = "missing_assessment", "missing_assessment"
    elif not actual:
        basis, priority = "unmapped_workflow", "material"
    elif context.get("fallback_available", {}).get("after") is False:
        basis, priority = "fallback_lost", "material"
    elif actual["classification"] == "unknown" or not advice:
        basis = priority = "uncertain"
    else:
        basis = priority = advice["impact"]
        if basis == "routine":
            return
    gap = dict(id=workflow, basis=basis, approved=approved, observed=actual, analysis=advice)
    details = dict(action="review_required", assessment_event=baseline.get("event"),
                   dependency_event=inventory.get("event"), trigger=metric,
                   signals=context, model_status=status, gaps=[gap])
    return SupplierReview(output["issue"], output["severity"][priority], output["summary"], details,
                          uncertain=basis == "uncertain")


def compile_sensor(doc):
    source, judge, out = doc["input"], doc["judge"], doc["output"]
    baseline, current = source["assessment"], source["dependencies"]
    topics = [baseline, current]
    if "signals" in doc:
        topics.extend([doc["signals"]["usage"], doc["signals"]["observation"]])
    if len(set(topics)) != len(topics):
        raise ValueError("Supplier input topics must differ")

    @sensor(doc["name"], *topics, version=doc["version"], cooldown=0,
            daily_calls=judge["daily_calls"])
    def observe(event, ctx):
        if event.type not in (baseline, current):
            return investigate_signal(event, ctx, doc)
        new = snapshot(event, source["max_functions"])
        key = "approved" if event.type == baseline else "observed"
        old = ctx.memory.get(key)
        if old and new["revision"] <= old["revision"]:
            if new["revision"] == old["revision"] and new["functions"] != old["functions"]:
                raise Unavailable("Conflicting snapshot revision")
            return
        ctx.memory[key] = new
        if old and old["functions"] == new["functions"]:
            return
        observed = ctx.memory.get("observed")
        if not observed or not observed["functions"]:
            return
        assessment = ctx.memory.get("approved")
        approved = assessment["functions"] if assessment else {}
        changes = {k: v for k, v in observed["functions"].items() if approved.get(k) != v
                   or v["classification"] == "unknown"}
        if not changes:
            return

        previous = old["functions"] if key == "observed" and old else {}
        evidence = {"approved": approved, "changed": changes,
                    "previous": {k: previous[k] for k in changes if k in previous}}
        reviews, status = ({}, "skipped")
        if assessment:
            reviews, status = analyze(ctx, judge, evidence, changes)
        gaps = []
        for function, use in changes.items():
            advice = reviews.get(function)
            if use["classification"] == "critical_or_important":
                basis = "critical_gap"
            elif not assessment:
                basis = "missing_assessment"
            elif use["classification"] == "unknown" or not advice:
                basis = "uncertain"
            else:
                basis = advice["impact"]
            if basis != "routine":
                gaps.append(dict(id=function, basis=basis, approved=approved.get(function),
                                 observed=use, analysis=advice))
        if gaps:
            severity = max(out["severity"][g["basis"]] for g in gaps)
            return SupplierReview(out["issue"], severity, out["summary"], dict(
                action="review_required", assessment_event=assessment["event"] if assessment else None,
                dependency_event=observed["event"], model_status=status, gaps=gaps),
                uncertain=all(g["basis"] == "uncertain" for g in gaps))
    return observe
