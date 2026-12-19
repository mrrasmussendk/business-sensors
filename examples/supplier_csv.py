"""Convert one complete inventory export for one arrangement to a JSON Lines event."""
import argparse
import csv
from dataclasses import asdict
import json
import sys

from business_sensors import Event, Unavailable
from business_sensors.d39 import snapshot


def convert(stream, *, tenant, entity, revision, occurred, available, event_id, approved=False):
    reader = csv.DictReader(stream)
    columns = ["id", "classification", "use"]
    if reader.fieldnames != columns:
        raise ValueError(f"Expected CSV header {','.join(columns)}")
    rows = list(reader)
    if not rows or any(None in row for row in rows):
        raise ValueError("Check empty export or extra columns")
    event = Event(event_id, "supplier.assessed" if approved else "supplier.dependencies-changed",
                  tenant, entity, occurred, available,
                  {"revision": revision, "complete": True, "functions": rows})
    snapshot(event, 25)  # Match the example YAML limit.
    return event


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("tenant", "entity", "event-id"):
        parser.add_argument("--" + name, required=True)
    for name in ("revision", "occurred", "available"):
        parser.add_argument("--" + name, type=int, required=True)
    parser.add_argument("--approved", action="store_true", help="Only for a signed-off scope export")
    parser.add_argument("--complete", action="store_true", required=True,
                        help="Confirm this export contains the entire arrangement scope")
    options = vars(parser.parse_args())
    del options["complete"]
    try:
        print(json.dumps(asdict(convert(sys.stdin, **options))))
    except (ValueError, Unavailable, csv.Error) as exc:
        parser.error(str(exc))
