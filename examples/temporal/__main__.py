"""Read twice after both writes. Close the store before either backtest."""
from contextlib import closing
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from business_sensors import Event, Variant, load_sensor
from business_sensors.connectors.orlog import OrlogFacts, iso
from business_sensors.core.temporal import capture

ROOT = Path(__file__).parent
APRIL = 1775001600
MAY = 1777593600
JUNE = 1780272000
ORIGINAL = Event("owner-may", "supplier.function-classified", "demo-bank", "supplier:pdf",
                 APRIL, MAY, {"classification": "critical_or_important"})
CORRECTED = replace(ORIGINAL, id="reassessment-june", available=JUNE,
                    data=dict(ORIGINAL.data, previous=ORIGINAL.id))


def snapshots():
    from orlog.config import OrlogConfig, WorkspaceConfig, RetrievalConfig
    from orlog.runtime import Runtime
    from orlog.server_tools import remember_tool
    from orlog.vault import generate_key
    from orlog.workspace import Workspace

    config = OrlogConfig(workspace=WorkspaceConfig(name="demo"), retrieval=RetrievalConfig(embedder="hashing"))
    os.environ.setdefault("ORLOG_VAULT_KEY", generate_key())
    with TemporaryDirectory() as folder, closing(Runtime(Workspace(Path(folder) / "demo"), config)) as host:
        provider = OrlogFacts.from_runtime(ORIGINAL.tenant, host)
        for recorded, value in [(APRIL, "standard"), (JUNE, "critical_or_important")]:
            remember_tool(host, f"Mortgage PDF classification is {value}", entity=ORIGINAL.entity,
                          attribute="classification", value=value, occurred_at=iso(APRIL), recorded_at=iso(recorded))
        return [capture(e, "classification", provider) for e in (ORIGINAL, CORRECTED)]


def demonstrate(events):
    frozen = [Event(**json.loads(json.dumps(asdict(e)))) for e in events]
    plan = Variant(load_sensor(ROOT / "sensor.yaml"))
    may = plan.run(frozen, cutoff=MAY)
    june = plan.run(frozen, cutoff=JUNE)
    for event, row in zip(frozen, june["trace"]):
        print(event.id, iso(event.occurred), iso(event.available), event.data.get("evidence"), row["status"])
    if may["counts"] != {"open": 1} or june["counts"] != {"open": 1, "quiet": 1}:
        raise RuntimeError("Unexpected decision history")
    if may["findings"] != june["findings"] or may["findings"][0]["uncertain"]:
        raise RuntimeError("The original detected gap must survive the correction")
    print("PASS: May detected the gap. June agrees with the owner. May's evidence remains intact.")


if __name__ == "__main__":
    demonstrate(snapshots())
