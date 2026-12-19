"""Replay one payment outage three ways, with scripted or live text labels."""
import argparse
from dataclasses import asdict
import json
import os

from business_sensors import ChatModel, Event, Runtime, load_sensor
from pathlib import Path
from examples.shared.streams import via_redis

PACK = Path(__file__).resolve().parent

START = 1767603600  # Monday 09:00 UTC
SERVICE = "payroll-approval"
COMPLAINTS = (
    "Our second signer taps approve and the payroll batch just spins. We cannot pay staff.",
    "Vi kan ikke godkende vores lønudbetalinger. Siden bliver ved med at indlæse.",
    "The wages file is stuck again when my colleague signs. This is unacceptable.",
    "The first signature worked, but the second drops us back at the start. Fix this please.",
)
OTHER = (
    "We approved payroll today. Why have you increased the payment fee?",
    "Min løn kom for sent sidste måned. I dag virker godkendelsen fint.",
    "How do I add a second signer to payroll next month?",
    "The approval worked. Please change our statement address.",
)


def scripted(question, evidence):
    """Hand-authored fixture. No inference and no incident or customer IDs."""
    labels = {s: "related" for s in COMPLAINTS}
    labels.update({s: "unrelated" for s in OTHER})
    return {"label": labels[evidence["text"]]}


def events(case, *, simulate_review=True):
    def row(key, topic, offset, **data):
        t = START + offset
        return Event(f"{case}-{key}", topic, "demo-bank", case, t, t, data)

    yield row("start", "service.unavailable", 0, service=SERVICE,
              supports_critical_or_important=True,
              symptom="Second signature hangs or resets during corporate payroll approval.")
    for i in range(300):
        texts = OTHER if case == "A" else COMPLAINTS
        client = 0 if case == "C" else i % 167
        yield row(i, "support.contact", 900 + 20*i, service=SERVICE,
                  message=f"m{i}", client=f"org-{client}", text=texts[i % len(texts)])
    yield row("boundary", "service.still-unavailable", 7200, service=SERVICE)
    yield row("check", "service.still-unavailable", 7201, service=SERVICE)
    yield row("restore", "service.restored", 7620, service=SERVICE)
    if case == "B" and simulate_review:
        yield row("review", "risk.complaints-assessed", 7680, reviewer="demo-incident-lead",
                  confirmed=True, messages=[f"m{i}" for i in range(167)],
                  visibility="Repeated reports from separate employers on the affected portal. "
                             "Multiple payroll teams saw the same failure during sign-off.")


def run(rows, model=scripted, url=None, model_id="scripted-impact"):
    with Runtime([load_sensor(PACK / "sensor.yaml")], model=model, model_id=model_id) as host:
        if url:
            return via_redis(rows, host, url, "impact")
        return [r for e in rows for r in host.ingest(e)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--redis", action="store_true")
    parser.add_argument("--live", action="store_true", help="Use a real model without simulated approval")
    parser.add_argument("--export", choices=list("ABC"), help="Print one input stream as JSONL")
    args = parser.parse_args()
    if args.export:
        for e in events(args.export, simulate_review=not args.live):
            print(json.dumps(asdict(e), ensure_ascii=False))
        return
    url = os.environ["REDIS_URL"] if args.redis else None
    model, name = scripted, "scripted-impact"
    if args.live:
        name = os.environ["SENSOR_MODEL"]
        model = ChatModel(os.environ["SENSOR_ENDPOINT"], name, token=os.getenv("SENSOR_TOKEN"))
    print("Live model, no approvals" if args.live else "Scripted labels and simulated reviewer")
    for case, description in zip("ABC", ("Other issues", "Many employers", "One employer")):
        rows = list(events(case, simulate_review=not args.live))
        trace = run(rows, model, url, name)
        if len(trace) != len(rows) or any(t["status"] == "unknown" for t in trace):
            raise RuntimeError("Incomplete simulation")
        print(f"\n{case} | {description} | 300 messages | 127 minutes down")
        stages = []
        for t in trace:
            if "details" not in t:
                continue
            d = t["details"]
            stages.append(d["stage"])
            seconds = t["at"] - START
            print(f"  {9+seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}  "
                  f"{d['stage']} | {d['candidate_clients']} candidate clients | "
                  f"{len(d['uncertain'])} unresolved ({len(d['fallback'])} model failures) | {t['summary']}")
        if not stages:
            print("  No escalation on this path.")
        print("  Distinct text lookups:", sum(len(t["requests"]) for t in trace))
        if not args.live and stages != (["review", "urgent", "major"] if case == "B" else []):
            raise RuntimeError("Unexpected classification path")


if __name__ == "__main__":
    main()
