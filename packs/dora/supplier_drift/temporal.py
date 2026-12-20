"""Single-function D39 comparison between owner evidence and an approved assessment."""
from business_sensors import Unavailable, sensor
from business_sensors.core.temporal import evidence_at
from .sensor import SupplierReview

GAP_SEVERITY = 3
CLASSES = ("standard", "critical_or_important")


def compile_sensor(doc):
    output = doc["output"]
    attribute = doc["input"]["attribute"]

    @sensor(doc["name"], doc["input"]["event"], version=doc["version"], cooldown=0, daily_calls=0)
    def observe(event, ctx):
        try:
            fact = evidence_at(event, attribute)
            observed = event.data["source"]["classification"]
            if observed not in CLASSES or fact.value not in CLASSES:
                raise Unavailable("Classification unresolved")
        except (KeyError, TypeError, ValueError, Unavailable) as exc:
            return SupplierReview(output["issue"], 1, output["review"],
                                  dict(reason=str(exc)), uncertain=True)
        if fact.value == observed:
            return
        return SupplierReview(output["issue"], GAP_SEVERITY, output["gap"],
                              dict(approved=fact.value, observed=observed, citation=fact.citation,
                                   recorded_at=fact.recorded_at, as_of=event.occurred,
                                   known_as_of=event.available, fingerprint=event.data["fingerprint"]))
    return observe
