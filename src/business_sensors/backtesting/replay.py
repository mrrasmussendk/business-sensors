"""Offline evaluation. Detection quality and review routing have different denominators."""
from collections import Counter
from dataclasses import dataclass, field

from ..core import Runtime, Sensor

MIN_VARIANTS = 2


def entities(rows):
    return {(r["tenant"], r["entity"]) for r in rows}


def rate(hits: int, total: int, missing=()):
    if missing or not total:
        return None
    return hits / total


def first_detections(findings: list) -> dict:
    first = {}
    for row in findings:
        if not row["uncertain"]:
            first.setdefault((row["tenant"], row["entity"]), row["at"])
    return first


def coverage(trace: list, findings: list, population: dict) -> dict:
    if any(type(value) is not bool for value in population.values()):
        raise ValueError("Outcomes must be mature booleans")
    fired = entities(trace)
    if not fired <= population.keys():
        raise ValueError("Outcome roster missing a triggered entity")
    positive = {key for key, value in population.items() if value}
    detected = set(first_detections(findings))
    reviews = entities(findings)
    unknown = entities(row for row in trace if row["status"] == "unknown")
    uncertain = entities(row for row in trace if row.get("uncertain"))
    unresolved = (unknown | uncertain) - detected
    hit = len(positive & detected)
    return dict(eligible=len(population), triggered=len(fired), positives=len(positive),
                never_triggered=len(population)-len(fired), missed_without_trigger=len(positive-fired),
                unknown_entities=len(unknown | uncertain), abstained_entities=len(unresolved),
                abstained_positives=len(unresolved & positive), reviewed_entities=len(reviews),
                review_hits=len(reviews & positive), observed_hits=hit,
                true_positives=hit, false_positives=len(detected-positive),
                false_negatives=len(positive-detected), true_negatives=len(population.keys()-positive-detected-unresolved),
                precision=rate(hit, len(detected), unknown),
                recall=rate(hit, len(positive), unknown))


@dataclass(frozen=True)
class Variant:
    spec: Sensor
    records: dict = field(default_factory=dict)
    model_id: str = "fixture-v1"
    cost_per_call_micros: int = 0

    def __post_init__(self):
        if type(self.cost_per_call_micros) is not int or self.cost_per_call_micros < 0:
            raise ValueError("Expected a nonnegative integer cost in microdollars")

    def run(self, events, population=None, cutoff=None) -> dict:
        if cutoff is not None and (type(cutoff) is not int or cutoff < 0):
            raise ValueError("Expected a nonnegative UTC cutoff")
        eligible = (e for e in events if cutoff is None or e.available <= cutoff)
        with Runtime([self.spec], records=self.records, model_id=self.model_id) as host:
            trace = [row for e in sorted(eligible, key=lambda x: x.available) for row in host.ingest(e)]
            findings = host.pending()
            answered = len(host.recordings())
        first = first_detections(findings)
        counts = Counter(row["status"] for row in trace)
        attempts = sum(len(row["requests"]) for row in trace)
        abstentions = sum(row["uncertain"] for row in findings)
        result = dict(sensor=self.spec.name, version=self.spec.version, model_id=self.model_id, cutoff=cutoff,
                      triggered_entities=len(entities(trace)), counts=dict(counts), requests=attempts, findings=findings, trace=trace,
                      first_detections=[dict(tenant=t, entity=e, at=at) for (t,e),at in first.items()],
                      workload=dict(reviews=len(findings), uncertain_reviews=abstentions,
                                    detection_reviews=len(findings)-abstentions, unknown=counts["unknown"],
                                    suppressed=counts["suppressed"]),
                      usage=dict(answer_rate=rate(answered, attempts), replayed_answers=answered, unanswered=attempts-answered, live_calls=0,
                                 cost_per_call_micros=self.cost_per_call_micros,
                                 estimated_cost_micros=attempts*self.cost_per_call_micros))
        if population is not None:
            result["coverage"] = coverage(trace, findings, population)
        return result


def compare(variants: dict, events, population, cutoff: int) -> dict:
    """Evaluate named versions against one frozen input sequence, each with its own recordings."""
    if len(variants) < MIN_VARIANTS or cutoff is None:
        raise ValueError("Provide at least two variants and a cutoff")
    frozen = tuple(events)
    return {name: variant.run(frozen, population, cutoff) for name, variant in variants.items()}


def backtest(spec, events, *, records=None, model_id="fixture-v1", population=None):
    """Retain the original offline API for callers without a cutoff or price."""
    return Variant(spec, records or {}, model_id).run(events, population)
