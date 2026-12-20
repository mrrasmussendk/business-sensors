"""A bounded semantic shortlist followed by independent, cited checks."""
from dataclasses import dataclass, replace

from business_sensors import Event, Sensor, Unavailable
from business_sensors.core import Context
from business_sensors.core.knowledge import KnowledgeProvider
from ..forgotten_lessons.sensor import GAP, Review, compare
from .catalog import payload, rank


@dataclass(frozen=True)
class Discovery(Sensor):
    collections: tuple

    def capture(self, event: Event, provider: KnowledgeProvider) -> Event:
        if event.type not in self.topics:
            raise ValueError("Unexpected event type")
        try:
            data = payload(event, provider.read(), self.collections)
        except (ValueError, Unavailable):
            data = {"procedure": event.data.get("procedure")}
        return replace(event, data=data)


def select(ctx: Context, event: Event, rows: list, doc: dict) -> list:
    choices = {row["id"]: row for row in rows}
    evidence = dict(procedure=event.data["procedure"], service=event.entity, candidates=rows)
    ids = ctx.investigate(doc["judge"]["select"], evidence).get("ids")
    if not isinstance(ids, list) or not ids:
        raise Unavailable("No confirmed match")
    if not all(isinstance(key, str) and key in choices for key in ids):
        raise Unavailable("Unknown lesson")
    if len(set(ids)) != len(ids) or len(ids) > doc["knowledge"]["max_candidates"]:
        raise Unavailable("Ambiguous or oversized selection")
    return [choices[key] for key in ids]


def check(ctx: Context, row: dict, procedure: str, question: str) -> dict:
    source = dict(lesson_id=row["id"], version=row["version"], service=row["service"],
                  collection=row["collection"])
    try:
        evidence = dict(lesson=row["text"], procedure=procedure, source=source)
        return dict(source, **compare(ctx, question, evidence))
    except (ValueError, Unavailable):
        return dict(source, decision="uncertain", reason="Missing judgment or unverified quote")


def compile_sensor(doc: dict) -> Discovery:
    names = tuple(doc["knowledge"]["collections"])
    output = doc["output"]

    def observe(event: Event, ctx: Context):
        source = {}
        try:
            rows = rank(event, names)
            source = dict(fingerprint=event.data["fingerprint"], lineage=event.data.get("lineage"))
            selected = select(ctx, event, rows, doc)
            question = doc["judge"]["question"]
            matches = [check(ctx, row, event.data["procedure"], question) for row in selected]
            decisions = {match["decision"] for match in matches}
            verdict = "uncertain" if "uncertain" in decisions else "consistent"
            details = dict(decision="gap" if "gap" in decisions else verdict, matches=matches,
                           searched=len(rows), **source)
        except (ValueError, Unavailable):
            details = dict(decision="uncertain", reason="Verify discovery scope, snapshot and selection", **source)
        decision = details["decision"]
        if decision == "consistent":
            return
        return Review(output["issue"], GAP if decision == "gap" else 1, output[decision], details,
                      uncertain=decision == "uncertain")

    return Discovery(doc["name"], doc["version"], tuple(doc["input"]["events"]),
                     0, doc["judge"]["daily_calls"], observe, names)
