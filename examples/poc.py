"""One self-checking retention scenario over real Redis Streams."""
import json
import os
from pathlib import Path
from uuid import uuid4

import redis

from business_sensors import Event, Runtime
from business_sensors.brokers import RedisStreams, run_worker
from business_sensors import load_sensor


def main():
    directory = Path(__file__).parent
    retention = load_sensor(directory / "sensors" / "retention.yaml")
    records = json.loads((directory / "answers.json").read_text())
    events = [Event(**json.loads(line)) for line in
              (directory / "events.jsonl").read_text().splitlines()]
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    prefix = f"poc:{uuid4().hex}"
    source, target = prefix + ":events", prefix + ":findings"

    def connect():
        return RedisStreams.connect(url, source, target, group="retention", consumer="demo")

    trace = []

    def report(row):
        trace.append(row["status"])
        print(row["entity"], row["event"], row["status"],
              row.get("reason", row.get("summary", "")))

    with redis.Redis.from_url(url) as client:
        try:
            with connect() as producer:
                for event in events:
                    producer.send(event)
            print(f"Sent {len(events)} deliveries including one duplicate. Using recorded judgments.")
            with Runtime([retention], records=records) as host:
                count = run_worker(host, connect(), limit=len(events),
                                   stop_when_idle=True, on_result=report)
                if count != len(events) or host.pending() or client.xpending(source, "retention")["pending"]:
                    raise RuntimeError("Incomplete delivery or unacknowledged messages")
            rows = [json.loads(fields[b"payload"]) for _, fields in client.xrange(target)]
            results = [(r["entity"], r["status"], r["severity"]) for r in rows]
            if trace != ["open", "quiet", "quiet", "suppressed", "escalate"]:
                raise RuntimeError(f"Unexpected decisions: {trace}")
            if results != [("A", "open", 2), ("A", "escalate", 3)]:
                raise RuntimeError(f"Unexpected findings: {results}")
            print("PASS: 9 deliveries, 5 evaluations, 2 published findings, 0 pending.")
        finally:
            client.delete(source, target)


if __name__ == "__main__":
    main()
