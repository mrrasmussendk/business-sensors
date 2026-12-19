"""Run D37, compare evidence judgments to rules, and optionally verify Redis delivery."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path

from business_sensors import ChatModel, Event, Runtime, load_sensor
from examples.shared.streams import via_redis
from .drill_rules import classify

PACK = Path(__file__).resolve().parent
DATA = PACK / "fixtures"


def events():
    return [Event(**json.loads(line)) for line in (DATA / "events.jsonl").read_text().splitlines()]


def decisions(trace):
    return {r["entity"]: (r["details"]["decision"] if "details" in r else "consistent")
            for r in trace}


def run(rows, *, live=False, judge="a", redis_url=None):
    if live:
        name = os.environ["SENSOR_MODEL"]
        model = ChatModel(os.environ["SENSOR_ENDPOINT"], name, token=os.getenv("SENSOR_TOKEN"))
        options = dict(model=model, model_id=name)
    else:
        options = dict(records=json.loads((DATA / ("answers.json" if judge == "a" else "judge-b.json")).read_text()))
    with Runtime([load_sensor(PACK / "sensor.yaml")], **options) as host:
        if redis_url:
            return via_redis(rows, host, redis_url, "d37")
        return [r for e in rows for r in host.ingest(e)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Send synthetic evidence to SENSOR_ENDPOINT")
    parser.add_argument("--redis", action="store_true")
    args = parser.parse_args()
    rows = events()
    documents = {}
    for e in rows:
        if e.type == "drill.document":
            documents.setdefault(e.entity, {})[e.data["ref"]] = e.data["text"]
    predictions = {"rules": {k: classify(v) for k, v in documents.items()}}
    url = os.environ["REDIS_URL"] if args.redis else None
    traces = {}
    for label in (["live"] if args.live else ["a", "b"]):
        trace = run(rows, live=args.live, judge=label, redis_url=url)
        if any(r["status"] not in ("open", "quiet") for r in trace):
            raise RuntimeError("Incomplete drill evaluation")
        traces[label] = trace
        predictions[label] = decisions(trace)
    # The answer key is used only after inference.
    expected = json.loads((DATA / "expected.json").read_text())
    print("Live inference" if args.live else "Replay of two recorded agent judgments")
    print("exercise   expected   " + "   ".join(predictions))
    for k, v in expected.items():
        print(f"{k}   {v:10} " + " ".join(f"{p[k]:10}" for p in predictions.values()))
    for label, pred in predictions.items():
        hits = sum(pred[k] == v for k, v in expected.items())
        print(label, f"{hits}/{len(expected)} exact labels", dict(Counter(pred.values())))
    for label, trace in traces.items():
        print(label, sum(len(r["requests"]) for r in trace), "model requests or recorded lookups")
    print("Example evaluation:", json.dumps(next(iter(traces.values()))[0], indent=2))
    if any(r.get("details", {}).get("method") == "fallback"
           for trace in traces.values() for r in trace):
        raise RuntimeError("Unresolved evidence or model error. Inspect review diagnostics.")
    if not args.live and any(predictions[label] != expected for label in traces):
        raise RuntimeError("Fixture regression")
    print("PASS: evaluation completed. Review suspected gaps and uncertain cases manually.")


if __name__ == "__main__":
    main()
