"""Run D37, compare evidence judgments to rules, and optionally verify Redis delivery."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
from uuid import uuid4

from business_sensors import ChatModel, Event, Runtime, load_sensor
from business_sensors.brokers import RedisStreams, run_worker
from .drill_rules import classify

PACK = Path(__file__).resolve().parents[1] / "packs/dora"
DATA = PACK / "drills"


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
        options = dict(records=json.loads((DATA / f"judge-{judge}.json").read_text()))
    with Runtime([load_sensor(PACK / "d37.yaml")], **options) as host:
        if redis_url:
            return via_redis(rows, host, redis_url)
        return [r for e in rows for r in host.ingest(e)]


def via_redis(rows, host, url, group="d37"):
    import redis
    prefix = group + ":" + uuid4().hex
    source, target = prefix + ":input", prefix + ":findings"

    def connect():
        return RedisStreams.connect(url, source, target, group=group, consumer="demo")

    trace = []
    with redis.Redis.from_url(url) as client:
        try:
            with connect() as writer:
                for row in rows:
                    writer.send(row)
            count = run_worker(host, connect(), limit=len(rows), stop_when_idle=True,
                               on_result=trace.append)
            findings = [json.loads(v[b"payload"]) for _, v in client.xrange(target)]
            if (count != len(rows) or host.pending() or client.xpending(source, group)["pending"]
                    or findings != [r for r in trace if "finding_id" in r]):
                raise RuntimeError("Incomplete Redis delivery")
        finally:
            client.delete(source, target)
    return trace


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
