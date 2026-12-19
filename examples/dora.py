"""One isolated DORA exercise over Redis Streams."""
import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

import redis

from business_sensors import ChatModel, Event, Runtime, load_sensor
from business_sensors.connectors import Connector
from business_sensors.brokers import RedisStreams, run_worker

PACK = Path(__file__).resolve().parents[1] / "packs/dora"


def mapped_events(supplier, inputs):
    maps = Path(__file__).parent / "connectors"
    expected = [Event(**json.loads(line)) for line in (PACK / inputs).read_text().splitlines()]
    if supplier:
        meta = json.loads((maps / "inventory.json").read_text())
        with (PACK / "inventory.csv").open(newline="") as stream:
            snapshot, = Connector(maps / "inventory.yaml").events(stream, metadata=meta)
        events = [snapshot if event.id == snapshot.id else event for event in expected]
    else:
        with (maps / "tickets.jsonl").open() as stream:
            events = Connector(maps / "tickets.yaml").events(stream)
        events.append(expected[-1])  # Separate scheduler tick
    if events != expected:
        raise RuntimeError("Export no longer matches the reference events")
    return events


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pack", choices=["d11", "d39", "signals"], default="d11")
    parser.add_argument("--live", action="store_true", help="Send selected synthetic evidence to SENSOR_ENDPOINT")
    args = parser.parse_args()
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    supplier = args.pack in ("d39", "signals")
    inputs = "supplier-events.jsonl" if supplier else "incidents.jsonl"
    answers = "supplier-answers.json" if supplier else "answers.json"
    prefix = args.pack + ":" + uuid4().hex
    source, target = prefix + ":input", prefix + ":findings"
    spec = load_sensor(PACK / ("d39.yaml" if supplier else "d11.yaml"))
    if args.pack == "signals":
        from .supplier_context import scenario, verify
        events = scenario()
        answers = "signal-answers.json"
        for e in events:
            if e.type in ("pdf.usage-compared", "supplier.signal"):
                print(e.type, e.data)
    else:
        events = mapped_events(supplier, inputs)
    if args.live:
        name = os.environ["SENSOR_MODEL"]
        model = ChatModel(os.environ["SENSOR_ENDPOINT"], name, token=os.getenv("SENSOR_TOKEN"))
        options = dict(model=model, model_id=name)
        print("Live model:", name)
    else:
        options = dict(records=json.loads((PACK / answers).read_text()))
        print("Offline simulation with scripted model answers")

    def connect():
        return RedisStreams.connect(url, source, target, group=args.pack, consumer="demo")

    trace = []
    with redis.Redis.from_url(url) as client:
        try:
            with connect() as writer:
                for event in events:
                    writer.send(event)
            with Runtime([spec], **options) as host:
                count = run_worker(host, connect(), limit=len(events), stop_when_idle=True,
                                   on_result=trace.append)
                if host.pending() or client.xpending(source, args.pack)["pending"] or count != len(events):
                    raise RuntimeError("Incomplete broker delivery")
            findings = [json.loads(v[b"payload"]) for _, v in client.xrange(target)]
            print(json.dumps({"evaluations": trace, "published": len(findings)}, indent=2))
            if len(trace) != (len(events) if supplier else 1) or any(
                    r["status"] == "unknown" for r in trace):
                raise RuntimeError("Review incomplete. Check the evaluation diagnostic.")
            if findings != [r for r in trace if "finding_id" in r]:
                raise RuntimeError("Published findings differ from the runtime decisions")
            if args.live:
                if any(f["details"].get("model_status") == "unavailable" for f in findings):
                    raise RuntimeError("Model unavailable. Review deterministic findings above.")
                return
            if args.pack == "signals":
                verify(trace, findings)
                return
            if supplier:
                result = [(f["event"], f["status"], f["severity"], f["details"]["gaps"][0]["basis"])
                          for f in findings]
                if result != [("MAP-3", "open", 2, "material"), ("MAP-4", "escalate", 3, "critical_gap")]:
                    raise RuntimeError("Unexpected supplier decisions")
                print("PASS: optional preview quiet, mandatory PDF flagged, critical use escalated, reassessment matched.")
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
