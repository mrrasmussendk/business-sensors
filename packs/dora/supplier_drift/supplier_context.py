"""Combine the local PDF export with supplier observations, then publish only aggregates."""
from dataclasses import asdict
import json
from pathlib import Path

from business_sensors import Event
from business_sensors.connectors import Connector
from examples.pdf_usage import compare, HERE

INITIAL_RECORDS = 3
PACK = Path(__file__).resolve().parent


def scenario():
    # The catalogue still shows the optional preview. No later inventory edits.
    baseline, _, optional = (Event(**json.loads(line)) for line in
                             (PACK / "fixtures/events.jsonl").read_text().splitlines()[:INITIAL_RECORDS])
    with (HERE / "pdf.csv").open(newline="") as stream:
        attempts = Connector(HERE / "pdf.yaml").events(stream)
    usage = compare(attempts, tenant=baseline.tenant, agreement=baseline.entity,
                    workflow="mortgage-offers", end=1776038400, as_of=1776038460, complete=True)
    signals = [Event(**json.loads(line)) for line in (PACK / "fixtures/signals.jsonl").read_text().splitlines()]
    return [baseline, optional, usage, *signals]


def verify(trace, findings):
    expected = [("PORTAL-1", "material"), ("BCP-1", "fallback_lost")]
    actual = [(row["event"], row["details"]["gaps"][0]["basis"]) for row in findings]
    if actual != expected or trace[2]["status"] != "quiet" or not trace[2]["requests"]:
        raise RuntimeError("Unexpected signal decisions")
    if len(findings[-1]["details"]["signals"]) != 6:
        raise RuntimeError("Missing signal context")
    print("PASS: 2 to 5 users stayed quiet. Customer exposure opened a review. Lost fallback forced follow-up.")


if __name__ == "__main__":
    for event in scenario():
        print(json.dumps(asdict(event)))
