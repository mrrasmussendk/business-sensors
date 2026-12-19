"""Read a complete export locally, write one workflow aggregate to stdout."""
import argparse
import csv
from dataclasses import asdict
import json
from pathlib import Path
import sys

from business_sensors.connectors import Connector
from business_sensors.core import nonempty
from .pdf_usage import compare


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mapping", type=Path)
    parser.add_argument("--agreement", required=True)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--end", type=int, required=True, help="Exclusive UTC epoch boundary")
    parser.add_argument("--as-of", type=int, required=True, help="Availability cutoff in UTC epoch seconds")
    parser.add_argument("--complete", action="store_true", required=True,
                        help="Confirm both weeks are complete for the selected scope")
    args = parser.parse_args()
    try:
        nonempty(args.agreement, args.workflow)
        connector = Connector(args.mapping)
        if connector.config["event"] != "pdf.attempt":
            raise ValueError("Expected a pdf.attempt mapping")
        attempts = connector.events(sys.stdin)
        if not any(e.entity == args.agreement and e.data.get("function") == args.workflow
                   and e.available <= args.as_of and args.end - 14 * 86400 <= e.occurred < args.end
                   for e in attempts):
            raise ValueError("No matching attempts. Check identifiers and coverage.")
        summary = compare(attempts, tenant=connector.config["tenant"], agreement=args.agreement,
                          workflow=args.workflow, end=args.end, as_of=args.as_of, complete=args.complete)
    except (ValueError, ImportError, OSError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(asdict(summary)))


if __name__ == "__main__":
    main()
