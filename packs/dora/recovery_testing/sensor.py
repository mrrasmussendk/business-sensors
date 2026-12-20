"""D37: compare a continuity claim with a bounded set of actual drill records."""
from dataclasses import dataclass
import re

from business_sensors.core import Finding, Unavailable, sensor


@dataclass(frozen=True)
class DrillReview(Finding):
    details: dict


def _text(value, limit):
    return isinstance(value, str) and value.strip() and len(value) <= limit


def _records(event, ctx, config):
    refs = event.data.get("documents")
    if (not isinstance(refs, dict) or not {"P", "R", "L"} <= refs.keys()
            or len(refs) > config["max_documents"]
            or not all(re.fullmatch("[A-Z]", key) and _text(value, 160)
                       for key, value in refs.items())
            or len(set(refs.values())) != len(refs)):
        raise Unavailable("Expected distinct P, R, L and optional attachment references")
    history = ctx.history(config["document"], days=config["history_days"],
                          limit=config["max_documents"] + 1)
    if len(history) > config["max_documents"]:
        raise Unavailable("Too many documents for this exercise version")
    by_id = {row.id: row for row in history}
    records = {}
    for ref, key in refs.items():
        row = by_id.get(key)
        if (row is None or row.data.get("ref") != ref or row.occurred > event.occurred
                or not _text(row.data.get("title"), 100) or not _text(row.data.get("text"), 2500)):
            raise Unavailable(f"Missing, mismatched or invalid drill evidence: {ref}")
        records[ref] = row
    return records


def _judge(ctx, question, records):
    passages = {ref: records[ref].data["text"] for ref in ("P", "R", "L")}
    available = {ref: row.data["title"] for ref, row in records.items() if ref not in passages}
    answer = ctx.investigate(question, {"passages": passages, "available": available})
    if "read" in answer:
        wanted = answer["read"]
        if (set(answer) != {"read"} or not isinstance(wanted, list) or not wanted
                or not all(isinstance(k, str) and k in available for k in wanted)
                or len(set(wanted)) != len(wanted)):
            raise Unavailable("Invalid request for drill evidence")
        passages.update({ref: records[ref].data["text"] for ref in wanted})
        answer = ctx.investigate(question, {"passages": passages, "available": {}})
    refs = answer.get("citations")
    if (set(answer) != {"decision", "reason", "citations"}
            or answer["decision"] not in ("gap", "consistent", "uncertain")
            or not _text(answer["reason"], 400) or not isinstance(refs, list)
            or not all(isinstance(k, str) for k in refs)
            or len(refs) != len(passages) or set(refs) != set(passages)):
        raise Unavailable("Invalid judgment or evidence references")
    # Copy the actual source passages. Never render a model-written quote as evidence.
    cites = [{"ref": ref, "event": records[ref].id, "text": passages[ref]} for ref in refs]
    return answer["decision"], answer["reason"], cites


def compile_sensor(doc):
    config, judge, output = doc["input"], doc["judge"], doc["output"]
    if config["review"] == config["document"]:
        raise ValueError("Review and evidence topics must differ")

    @sensor(doc["name"], config["review"], version=doc["version"], cooldown=0,
            daily_calls=judge["daily_calls"])
    def observe(event, ctx):
        try:
            records = _records(event, ctx, config)
            decision, reason, citations = _judge(ctx, judge["question"], records)
        except Unavailable as exc:
            decision, reason, citations = "uncertain", str(exc), []
        if decision == "consistent":
            return
        return DrillReview(output["issue"], output["severity"][decision], output["summary"],
                           dict(action="review_required", decision=decision, reason=reason,
                                citations=citations, method="model" if citations else "fallback"),
                           uncertain=decision == "uncertain")
    return observe
