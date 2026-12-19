"""One isolated DORA exercise over Redis Streams."""
import argparse
import json
import os
from pathlib import Path

from examples.shared.streams import via_redis

from business_sensors import ChatModel, Event, Runtime, load_sensor
from business_sensors.connectors import Connector


def mapped_events(supplier, inputs, folder):
    maps = Path(__file__).resolve().parent.parent.parent / "examples/connectors"
    expected = [Event(**json.loads(line)) for line in (folder / inputs).read_text().splitlines()]
    if supplier:
        meta = json.loads((maps / "inventory.json").read_text())
        with (folder / "inventory.csv").open(newline="") as stream:
            snapshot, = Connector(maps / "inventory.yaml").events(stream, metadata=meta)
        events = [snapshot if event.id == snapshot.id else event for event in expected]
    else:
        with (maps / "tickets.jsonl").open() as stream:
            events = Connector(maps / "tickets.yaml").events(stream)
        events.append(expected[-1])  # Separate scheduler tick
    if events != expected:
        raise RuntimeError("Export no longer matches the reference events")
    return events


EXPECTED_CLIENTS = 11
EXPECTED_COST = 10_600_000
MATERIAL = 2
CRITICAL = 3


def verify_incidents(findings):
    if len(findings) != 1:
        raise RuntimeError("Expected one matching broker finding")
    groups = findings[0]["details"]["groups"]
    if (len(groups) != 1 or set(groups[0]["ids"]) != {"INC-104", "INC-387"}
            or groups[0]["totals"]["clients"] != EXPECTED_CLIENTS
            or groups[0]["totals"]["cost_cents"] != EXPECTED_COST
            or {k for k, v in groups[0]["categories"].items() if v} != {"9(1)", "9(6)"}):
        raise RuntimeError("Unexpected impact assessment")
    print("PASS: 11 of 100 clients, EUR 106000, one human review, no regulatory submission.")


def verify_supplier(findings):
    result = [(f["event"], f["status"], f["severity"], f["details"]["gaps"][0]["basis"])
              for f in findings]
    if result != [("MAP-3", "open", MATERIAL, "material"), ("MAP-4", "escalate", CRITICAL, "critical_gap")]:
        raise RuntimeError("Unexpected supplier decisions")
    print("PASS: optional preview quiet, mandatory PDF flagged, critical use escalated, reassessment matched.")


def options(args, folder):
    if args.live:
        name = os.environ["SENSOR_MODEL"]
        model = ChatModel(os.environ["SENSOR_ENDPOINT"], name, token=os.getenv("SENSOR_TOKEN"))
        print("Live model:", name)
        return dict(model=model, model_id=name)
    answers = "signal-answers.json" if args.signals else "answers.json"
    print("Offline simulation with scripted model answers")
    return dict(records=json.loads((folder / answers).read_text()))


def check_results(trace, args, expected):
    findings = [r for r in trace if "finding_id" in r]
    print(json.dumps({"evaluations": trace, "published": len(findings)}))
    if len(trace) != expected or any(r["status"] == "unknown" for r in trace):
        raise RuntimeError("Review incomplete. Check the evaluation diagnostic.")
    if args.live:
        if any(f["details"].get("model_status") == "unavailable" for f in findings):
            raise RuntimeError("Model unavailable. Review deterministic findings above.")
    elif args.signals:
        from .supplier_drift.supplier_context import verify
        verify(trace, findings)
    elif expected == 1:
        verify_incidents(findings)
    else:
        verify_supplier(findings)


def main(pack: str):
    parser = argparse.ArgumentParser()
    parser.add_argument("--signals", action="store_true")
    parser.add_argument("--live", action="store_true", help="Send selected synthetic evidence to SENSOR_ENDPOINT")
    args = parser.parse_args()
    url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    supplier = pack == "supplier_drift"
    if args.signals and not supplier:
        parser.error("--signals requires the supplier demo")
    root = Path(__file__).parent / pack
    folder = root / "fixtures"
    if args.signals:
        from .supplier_drift.supplier_context import scenario
        events = scenario()
        for e in events:
            if e.type in ("pdf.usage-compared", "supplier.signal"):
                print(e.type, e.data)
    else:
        events = mapped_events(supplier, "events.jsonl", folder)
    with Runtime([load_sensor(root / "sensor.yaml")], **options(args, folder)) as host:
        trace = via_redis(events, host, url, "signals" if args.signals else pack)
    check_results(trace, args, len(events) if supplier else 1)
