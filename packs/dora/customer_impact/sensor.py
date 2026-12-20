"""One continuous outage, one case. Model judgments only prioritise evidence."""
from dataclasses import dataclass

from business_sensors.core import Finding, Unavailable, digest, sensor


@dataclass(frozen=True)
class Impact(Finding):
    details: dict


def _text(v, limit=160):
    return isinstance(v, str) and v.strip() and len(v) <= limit


def _require(ok, reason):
    if not ok:
        raise Unavailable(reason)


def _contact(ctx, e, judge):
    m, d = ctx.memory, e.data
    _require(_text(d.get("service")), "Missing service")
    if d["service"] != m["service"]:
        return
    key, client = d.get("message"), d.get("client")
    _require(_text(key) and _text(client), "Missing message or verified client ID")
    # Only an authorised connector can supply a pre-verified attribution.
    label = d.get("verified")
    text = d.get("text")
    _require(label in ("related", "unrelated") or
             (label is None and _text(text, 2000)), "Invalid contact evidence")
    fingerprint = digest([client, text, label, e.occurred])
    old = m["messages"].get(key)
    if old:
        _require(old["hash"] == fingerprint, "Conflicting contact ID")
        return
    if label is not None:
        method = "verified"
    else:
        signature = digest(text)
        method = "model"
        label = m["cache"].get(signature)
        if label is None:
            try:
                reply = ctx.investigate(judge["question"], {"symptom": m["symptom"], "text": text})
                _require(set(reply) == {"label"} and reply["label"] in
                         ("related", "unrelated", "uncertain"), "Invalid response")
                label = m["cache"][signature] = reply["label"]
            except Unavailable:
                label, method = "uncertain", "fallback"
    m["messages"][key] = dict(client=client, label=label, method=method, hash=fingerprint,
                              event=e.id, available=e.available)


def _review(m, e):
    d = e.data
    refs = d.get("messages")
    _require(_text(d.get("reviewer")) and _text(d.get("visibility"), 1000)
             and type(d.get("confirmed")) is bool and isinstance(refs, list) and refs
             and all(_text(k) and k in m["messages"] for k in refs)
             and len(set(refs)) == len(refs), "Review needs known evidence, reviewer and visibility")
    _require(e.occurred >= m.get("assessment", {}).get("at", 0)
             and all(m["messages"][k]["available"] <= e.occurred for k in refs),
             "Stale review or future evidence")
    # A reviewer may override any model label, including missed complaints.
    clients = {m["messages"][k]["client"] for k in refs}
    _require(not d["confirmed"] or len(clients) > 1, "Different clients required")
    if not d["confirmed"]:
        for key in refs:
            m["messages"][key]["label"] = "dismissed"
    m["assessment"] = dict(event=e.id, at=e.occurred, confirmed=d["confirmed"], clients=len(clients),
                           messages=refs)


def compile_sensor(doc):
    topics, judge, out = doc["input"], doc["judge"], doc["output"]
    roles = {topic: role for role, topic in topics.items()}
    if len(roles) != len(topics):
        raise ValueError("Impact input topics must differ")

    @sensor(doc["name"], *roles, version=doc["version"], cooldown=0,
            daily_calls=judge["daily_calls"])
    def observe(e, ctx):
        m, d, role = ctx.memory, e.data, roles[e.type]
        if role == "start":
            _require(not m and _text(d.get("service")) and _text(d.get("symptom"), 500)
                     and type(d.get("supports_critical_or_important")) is bool,
                     "Expected one mapped outage per incident ID")
            m.update(service=d["service"], symptom=d["symptom"], start=e.occurred,
                     critical=d["supports_critical_or_important"], through=e.occurred,
                     source=e.id, restored=False, messages={}, cache={})
            return
        _require(m and e.occurred >= m["start"], "Missing outage or earlier event")
        if not m["critical"] or m.get("stage") == "major":
            return
        if role in ("check", "restore"):
            _require(d.get("service") == m["service"] and not m["restored"]
                     and e.occurred >= m["through"], "Conflicting downtime evidence")
            m.update(through=e.occurred, restored=role == "restore", source=e.id)
        elif role == "contact":
            _contact(ctx, e, judge)
        else:
            _review(m, e)
            m["stage"] = None

        seconds = m["through"] - m["start"]
        over = seconds > 7200
        assessment = m.get("assessment", {})
        confirmed = assessment.get("confirmed") is True
        related = {k: v for k, v in m["messages"].items() if v["label"] == "related"}
        clients = len({v["client"] for v in related.values()})
        uncertain = [k for k, v in m["messages"].items() if v["label"] == "uncertain"]
        if confirmed and over:
            stage = "major"
        elif confirmed:
            m["stage"] = None
            return
        elif clients > 1 or uncertain:
            stage = "urgent" if over else "review"
        else:
            return
        if m.get("stage") == stage:
            return
        m["stage"] = stage
        details = dict(stage=stage, downtime_seconds=seconds, downtime_event=m["source"],
                       candidate_clients=clients, related=list(related), uncertain=uncertain,
                       fallback=[k for k in uncertain if m["messages"][k]["method"] == "fallback"],
                       assessment=assessment or None)
        return Impact(out["issue"], {"review": 1, "urgent": 2, "major": 3}[stage],
                      out[stage], details, uncertain=stage != "major")
    return observe
