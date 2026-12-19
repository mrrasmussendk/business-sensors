"""Count active users locally. Publish only the aggregate, never the actor keys."""
from dataclasses import asdict
import json
from pathlib import Path

from business_sensors import Event, Runtime, load_sensor
from business_sensors.connectors import Connector
from business_sensors.core import digest, nonempty

HERE = Path(__file__).parent / "connectors"
WEEK = 7 * 86400


def compare(events, *, tenant, agreement, workflow, end, as_of, complete):
    if complete is not True or as_of < end:
        raise ValueError("Confirm coverage of both closed weeks before comparing")
    previous, current = set(), set()
    for event in events:
        if (event.tenant != tenant or event.entity != agreement or event.type != "pdf.attempt"
                or event.available > as_of or not end - 2 * WEEK <= event.occurred < end):
            continue
        data = event.data
        nonempty(data.get("function"))
        if data["function"] != workflow:
            continue
        if data.get("kind") not in ("human", "service") or type(data.get("success")) is not bool:
            raise ValueError("Missing actor type or result")
        if data["kind"] == "human" and data["success"]:
            nonempty(data.get("actor"))
            bucket = previous if event.occurred < end - WEEK else current
            bucket.add(data["actor"])
    return Event(id=digest(["pdf-usage", tenant, agreement, workflow, end, as_of]),
                 type="pdf.usage-compared", tenant=tenant, entity=agreement,
                 occurred=end, available=as_of, data=dict(
                     workflow=workflow, previous_users=len(previous), current_users=len(current),
                     net_new=len(current) - len(previous)))


if __name__ == "__main__":
    with (HERE / "pdf.csv").open(newline="") as stream:
        attempts = Connector(HERE / "pdf.yaml").events(stream)
    summary = compare(attempts, tenant="demo-bank", agreement="DocCloud:agreement-42:pdf",
                      workflow="mortgage-offers", end=1776038400, as_of=1776038460, complete=True)
    with Runtime([load_sensor(HERE / "growth.yaml")]) as runtime:
        runtime.ingest(summary)
        print(json.dumps({"aggregate": asdict(summary), "findings": runtime.pending()}, indent=2))
