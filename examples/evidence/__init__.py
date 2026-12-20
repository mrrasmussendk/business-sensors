"""Use the v0.8 YAML sensors with a PostgreSQL-backed verification step."""
from pathlib import Path

from business_sensors import Event, Runtime, load_sensors
from business_sensors.connectors.evidence import PostgresClaims
from examples.claims import JUNE, MAY, ROOT, SERVICE, TENANT

LEDGER = Path("/ledger/recovery.jsonl")
RESTORE = "UPDATE public.drills SET visible = true WHERE tenant = 'demo-bank' AND id = 'R2'"
EDIT = "UPDATE public.drills SET value = 'passed' WHERE tenant = 'demo-bank' AND id = 'R2'"


def check(host: Runtime, verifier: PostgresClaims, label: str, expected: str):
    report = Event(label, "recovery.claim", TENANT, SERVICE, JUNE, JUNE,
                   dict(attribute="restore_test", value="passed", citation="R2"))
    captured = verifier.capture(report)
    result, = host.ingest(captured)
    evidence = captured.data["evidence"]
    print(label, evidence, result["status"], flush=True)
    if evidence.get("reason") != expected:
        raise RuntimeError("Unexpected report decision")
    return evidence["snapshot_id"]


def demonstrate(reader: str, writer: str, ledger: Path):
    import psycopg

    verifier = PostgresClaims(TENANT, reader, ledger)
    with Runtime(load_sensors(ROOT)) as host:
        host.ingest(Event("R2", "recovery.drill", TENANT, SERVICE, MAY, MAY, dict(result="failed")))
        print("Independent drill alert", host.pending()[0]["event"], flush=True)
        with psycopg.connect(writer, autocommit=True) as db:
            check(host, verifier, "partial", "INCOMPLETE_HISTORY")
            db.execute(RESTORE)
            receipt = check(host, verifier, "original", "UNSUPPORTED")
            print("Original receipt", receipt, flush=True)
            db.execute(EDIT)
            check(host, verifier, "fresh", "SUPPORTED")
        offline = PostgresClaims(TENANT, "host=127.0.0.1 port=1 dbname=recovery", ledger)
        check(host, offline, "outage", "SOURCE_UNAVAILABLE")
    return receipt
