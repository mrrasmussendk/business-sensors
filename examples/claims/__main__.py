"""Run Heimdall on a fresh synthetic Orlog, then simulate a storage outage."""
import argparse
from examples.shared.workspace import temporary_orlog

from business_sensors.connectors.claims import OrlogClaims
from business_sensors.connectors.orlog import iso
from . import DRILLS, TENANT, run


def disconnected():
    raise TimeoutError("Simulated storage outage")


def connected():
    from orlog.server_tools import remember_tool

    with temporary_orlog("claims") as host:
        ids = {}
        for label, (entity, value, at) in DRILLS.items():
            record = remember_tool(host, f"Restore test {value}", entity=entity, attribute="restore_test",
                                   value=value, occurred_at=iso(at), recorded_at=iso(at))
            ids[label] = record["event_id"]
        print("Orlog available", ids)
        return run(OrlogClaims(TENANT, host.log.read_all), ids)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--outage", action="store_true", help="Run only the unavailable case")
    if not parser.parse_args().outage:
        connected()
    print("Orlog unavailable")
    run(OrlogClaims(TENANT, disconnected), {key: key for key in DRILLS})
