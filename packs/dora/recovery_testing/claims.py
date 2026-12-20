"""Evaluate a captured recovery report claim without accessing live evidence."""
from business_sensors import Unavailable, sensor
from business_sensors.core.claims import REJECTED, verdict_at
from .sensor import DrillReview

GAP = 2


def compile_sensor(doc):
    output = doc["output"]

    @sensor(doc["name"], doc["input"]["event"], version=doc["version"], cooldown=0, daily_calls=0)
    def observe(event, ctx):
        details = dict(report=event.id, service=event.entity, as_of=event.occurred, known_as_of=event.available)
        try:
            verdict = verdict_at(event)
            evidence = event.data["evidence"]
            if "snapshot_id" in evidence:
                details.update(snapshot_id=evidence["snapshot_id"], reason=evidence["reason"])
            source = event.data["source"]
            if source["attribute"] != "restore_test" or source["value"] not in ("passed", "failed"):
                raise Unavailable("Unexpected recovery claim")
            details.update(value=source["value"], citation=source["citation"], fingerprint=event.data["fingerprint"])
        except (Unavailable, KeyError, TypeError, ValueError):
            verdict = "INVALID"
        if verdict == "VERIFIED":
            return
        details["verdict"] = verdict
        if verdict in REJECTED:
            return DrillReview(output["issue"], GAP, output["gap"], details)
        return DrillReview(output["issue"], 1, output["review"], details, uncertain=True)

    return observe
