"""Compare the same three changes using recorded judgments and optional memory."""
import json
import os
from pathlib import Path

from business_sensors import Event, Runtime, load_sensor
from business_sensors_openlore import OpenLore
from .sensor import capture

ROOT = Path(__file__).parent
FIXTURES = ROOT / "fixtures"


def proposals(origin: str):
    for line in (FIXTURES / "events.jsonl").read_text().splitlines():
        event = Event(**json.loads(line))
        if origin:
            provider = OpenLore(origin, "/lessons/replay.json", os.getenv("OPENLORE_TOKEN", ""))
            yield capture(event, provider, "PIR-27")
        else:
            yield event


def main():
    origin = os.getenv("OPENLORE_ORIGIN", "")
    print("Knowledge:", origin or "frozen snapshots", "| Model: recorded examples")
    spec = load_sensor(ROOT / "sensor.yaml")
    records = json.loads((FIXTURES / "answers.json").read_text())
    with Runtime([spec], records=records) as host:
        for event in proposals(origin):
            result, = host.ingest(event)
            print(event.id, event.data["procedure"])
            print(json.dumps(result.get("details", result["status"])))
        if host.recordings() != records:
            raise SystemExit("Evidence differs from fixtures. Inspect the reviews.")


if __name__ == "__main__":
    main()
