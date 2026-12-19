"""Capture input from stdin or run the recorded three-change demonstration."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys

from business_sensors import Event, Runtime, load_sensor
from business_sensors_openlore import OpenLore

ROOT = Path(__file__).parent
FIXTURES = ROOT / "fixtures"


class Sample:
    def read(self) -> dict:
        return json.loads((ROOT / "knowledge/catalog.json").read_text())


def main():
    spec = load_sensor(ROOT / "sensor.yaml")
    origin = os.getenv("OPENLORE_ORIGIN")
    if origin:
        source = OpenLore(origin, "/catalog.json", os.getenv("OPENLORE_TOKEN", ""))
    else:
        source = Sample()
    if sys.argv[1:] == ["--capture"]:
        if not origin:
            raise SystemExit("Set OPENLORE_ORIGIN for intake")
        for line in sys.stdin:
            event = spec.capture(Event(**json.loads(line)), source)
            print(json.dumps(asdict(event)))
            sys.stdout.flush()
        return
    records = json.loads((FIXTURES / "answers.json").read_text())
    lines = (FIXTURES / "changes.jsonl").read_text().splitlines()
    print("Source:", origin or "local catalog", "| Model: recorded")
    with Runtime([spec], records=records) as host:
        for line in lines:
            event = spec.capture(Event(**json.loads(line)), source)
            result, = host.ingest(event)
            print(event.id, event.data["procedure"])
            print(json.dumps(result.get("details", result["status"])))
        if host.recordings() != records:
            raise SystemExit("Demo evidence or answers changed. Inspect the reviews.")


if __name__ == "__main__":
    main()
