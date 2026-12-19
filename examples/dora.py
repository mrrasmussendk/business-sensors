"""One isolated monthly D11 exercise over Redis Streams."""
import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

import redis

from business_sensors import ChatModel, Event, Runtime, load_sensor
from business_sensors.brokers import RedisStreams, run_worker

PACK = Path(__file__).resolve().parents[1] / "packs/dora"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Send synthetic IDs and notes to SENSOR_ENDPOINT")
    args = parser.parse_args()
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    prefix = "d11:" + uuid4().hex
    source, target = prefix + ":input", prefix + ":findings"
    spec = load_sensor(PACK / "d11.yaml")
    events = [Event(**json.loads(line)) for line in (PACK / "incidents.jsonl").read_text().splitlines()]
    if args.live:
        name = os.environ["SENSOR_MODEL"]
        model = ChatModel(os.environ["SENSOR_ENDPOINT"], name, token=os.getenv("SENSOR_TOKEN"))
        options = dict(model=model, model_id=name)
        print("Live model:", name)
    else:
        options = dict(records=json.loads((PACK / "answers.json").read_text()))
        print("Offline simulation with a scripted cause grouping")

    def connect():
        return RedisStreams.connect(url, source, target, group="d11", consumer="demo")

    trace = []
    with redis.Redis.from_url(url) as client:
        try:
            with connect() as writer:
                for event in events:
                    writer.send(event)
            with Runtime([spec], **options) as host:
                count = run_worker(host, connect(), limit=len(events), stop_when_idle=True,
                                   on_result=trace.append)
                if host.pending() or client.xpending(source, "d11")["pending"] or count != len(events):
                    raise RuntimeError("Incomplete broker delivery")
            findings = [json.loads(v[b"payload"]) for _, v in client.xrange(target)]
            print(json.dumps({"evaluations": trace, "published": len(findings)}, indent=2))
            if len(trace) != 1 or trace[0]["status"] == "unknown":
                raise RuntimeError("Review incomplete. Check the evaluation diagnostic.")
            if args.live:
                return
            if len(findings) != 1 or trace != findings:
                raise RuntimeError("Expected one matching broker finding")
            groups = findings[0]["details"]["groups"]
            if (len(groups) != 1 or set(groups[0]["ids"]) != {"INC-104", "INC-387"}
                    or groups[0]["totals"]["clients"] != 11
                    or groups[0]["totals"]["cost_cents"] != 10600000
                    or {k for k, v in groups[0]["categories"].items() if v} != {"9(1)", "9(6)"}):
                raise RuntimeError("Unexpected impact assessment")
            print("PASS: 11 of 100 clients, EUR 106000, one human review, no regulatory submission.")
        finally:
            client.delete(source, target)


if __name__ == "__main__":
    main()
