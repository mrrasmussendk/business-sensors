"""Alternative report drafts about one Payments recovery test."""
from pathlib import Path

from business_sensors import Event, Runtime, load_sensors
from business_sensors.core.claims import capture_claim

ROOT = Path(__file__).parent
TENANT = "demo-bank"
SERVICE = "service:payments"
JAN = 1767225600
MAY = 1777593600
JUNE = 1780272000
DRILLS = {"R1": (SERVICE, "passed", JAN),
          "R2": (SERVICE, "failed", MAY),
          "R3": ("service:cards", "passed", MAY)}
DRAFTS = {"stale": ("passed", "R1"), "wrong-service": ("passed", "R3"),
          "contradiction": ("passed", "R2"), "accurate": ("failed", "R2")}


def reports(ids):
    for draft, (value, label) in DRAFTS.items():
        yield Event(draft, "recovery.claim", TENANT, SERVICE, JUNE, JUNE,
                    dict(attribute="restore_test", value=value, citation=ids[label]))


def run(verifier, ids):
    with Runtime(load_sensors(ROOT)) as host:
        for label, (entity, value, at) in DRILLS.items():
            host.ingest(Event(label, "recovery.drill", TENANT, entity, at, at, dict(result=value)))
        print("Independent drill alerts:", [row["event"] for row in host.pending()], flush=True)
        for event in reports(ids):
            snapshot = capture_claim(event, verifier)
            row, = host.ingest(snapshot)
            action = "uncertain review" if row.get("uncertain") else row["status"]
            print(event.id, event.data["value"], snapshot.data["evidence"]["verdict"], action)
        return host.pending()
