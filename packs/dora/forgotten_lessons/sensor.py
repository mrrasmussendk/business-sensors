"""Freeze approved evidence at intake. Evaluation never calls a knowledge service."""
from dataclasses import dataclass, replace

from business_sensors import Event, Finding, Unavailable, sensor
from business_sensors.core import Context, digest, nonempty
from business_sensors.core.knowledge import KnowledgeProvider

GAP = 2
FIELDS = ("id", "version", "tenant", "service", "published", "expires", "status", "text")


@dataclass(frozen=True)
class Review(Finding):
    details: dict


def validate(event: Event, lesson: dict, expected: str) -> None:
    if not isinstance(lesson, dict) or set(lesson) != set(FIELDS):
        raise Unavailable("Missing lesson")
    if lesson["tenant"] != event.tenant or lesson["service"] != event.entity:
        raise Unavailable("Scope mismatch")
    if lesson["id"] != expected or lesson["status"] != "approved":
        raise Unavailable("Wrong or unapproved lesson")
    start, end = lesson["published"], lesson["expires"]
    if type(start) is not int or type(end) is not int or not 0 <= start <= event.available < end:
        raise Unavailable("Outside publication window")
    nonempty(lesson["version"], lesson["text"], event.data.get("procedure"))


def capture(event: Event, provider: KnowledgeProvider, expected: str) -> Event:
    """Replace any caller-supplied snapshot. Persist the returned event before delivery."""
    data = {"procedure": event.data.get("procedure")}
    try:
        lesson = provider.read()
        validate(event, lesson, expected)
        data = dict(data, lesson=lesson.copy(), fingerprint=digest(lesson))
    except (Unavailable, ValueError):
        return replace(event, data=data)
    return replace(event, data=data)


def compare(ctx: Context, question: str, evidence: dict) -> dict:
    reply = ctx.investigate(question, evidence)
    if reply.get("decision") not in ("gap", "consistent", "uncertain"):
        raise Unavailable("Invalid decision")
    for field in ("lesson", "procedure"):
        quote = reply.get(field + "_quote")
        nonempty(quote)
        if quote not in evidence[field]:
            raise Unavailable("Unverified citation")
    return {key: reply[key] for key in ("decision", "lesson_quote", "procedure_quote")}


def evaluate(event: Event, ctx: Context, doc: dict) -> dict:
    lesson = event.data.get("lesson")
    validate(event, lesson, doc["input"]["lesson_id"])
    if digest(lesson) != event.data.get("fingerprint"):
        raise Unavailable("Changed snapshot")
    source = dict(lesson_id=lesson["id"], version=lesson["version"], fingerprint=digest(lesson))
    evidence = dict(lesson=lesson["text"], procedure=event.data["procedure"])
    try:
        return dict(source, **compare(ctx, doc["judge"]["question"], evidence))
    except (Unavailable, ValueError):
        return dict(source, decision="uncertain", reason="Judgment unavailable or unverified")


def compile_sensor(doc: dict):
    output = doc["output"]

    @sensor(doc["name"], doc["input"]["event"], version=doc["version"],
            cooldown=0, daily_calls=doc["judge"]["daily_calls"])
    def observe(event: Event, ctx: Context):
        try:
            details = evaluate(event, ctx, doc)
        except (Unavailable, ValueError):
            details = dict(decision="uncertain", reason="Check procedure and approved lesson")
        decision = details["decision"]
        if decision == "consistent":
            return
        return Review(output["issue"], GAP if decision == "gap" else 1, output[decision], details,
                      uncertain=decision == "uncertain")

    return observe
