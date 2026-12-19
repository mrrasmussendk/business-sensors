"""Isolated replay with recorded responses and an independent outcome roster."""
from collections import Counter
from ..core import Runtime


def backtest(spec, events, *, records=None, model_id="fixture-v1", population=None):
    """population maps (tenant, entity) to a mature bool outcome for this window."""
    with Runtime([spec], records=records, model_id=model_id) as host:
        trace = [r for e in sorted(events, key=lambda x:x.available) for r in host.ingest(e)]
        findings = host.pending()
    result = dict(counts=dict(Counter(r["status"] for r in trace)),
                  requests=sum(len(r["requests"]) for r in trace),
                  findings=findings, trace=trace)
    if population is not None:
        if any(type(v) is not bool for v in population.values()):
            raise ValueError("Outcomes must be mature booleans")
        def entities(rows):
            return {(r["tenant"],r["entity"]) for r in rows}
        fired, noticed = entities(trace), entities(findings)
        if not fired <= population.keys():
            raise ValueError("Outcome roster missing a triggered entity")
        uncertain = entities(r for r in trace if r["status"]=="unknown")
        positive = {k for k,v in population.items() if v}
        hit = len(positive & noticed)
        # When a judgment is missing, later decisions may also have changed.
        result["coverage"] = dict(eligible=len(population), triggered=len(fired),
            never_triggered=len(population)-len(fired), positives=len(positive),
            missed_without_trigger=len(positive-fired), unknown_entities=len(uncertain),
            observed_hits=hit,
            precision=hit/len(noticed) if noticed and not uncertain else None,
            recall=hit/len(positive) if positive and not uncertain else None)
    return result
