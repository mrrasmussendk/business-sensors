"""Small, finite export batches. Reader plugins are registered by trusted Python."""
import argparse
import csv
from dataclasses import asdict
import json
from pathlib import Path
import re
import sys

from ..core import Event, encode
from ..extensions.declarative import read_connector


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def json_lines(stream):
    for line in stream:
        if line.strip():
            yield json.loads(line, object_pairs_hook=unique)


def csv_rows(stream):
    rows = csv.DictReader(stream, strict=True)
    names = rows.fieldnames
    if not names or len(names) != len(set(names)) or not all(n.strip() for n in names):
        raise ValueError("Expected distinct nonempty CSV headers")
    for row in rows:
        if None in row or None in row.values():
            raise ValueError(f"Wrong column count at CSV line {rows.line_num}")
        yield row


def project(row, fields):
    if not isinstance(row, dict):
        raise ValueError("Expected an object")
    result = {}
    for name, spec in fields.items():
        key = spec if isinstance(spec, str) else spec["field"]
        if key not in row:
            raise ValueError(f"Missing field {key}")
        value = row[key]
        if isinstance(spec, dict):
            kind = spec["as"]
            if kind == "integer" and type(value) is not int:
                if not isinstance(value, str) or not re.fullmatch(r"-?[0-9]+", value):
                    raise ValueError(f"Expected integer for {key}")
                value = int(value)
            if kind == "boolean" and type(value) is not bool:
                if value not in ("true", "false"):
                    raise ValueError(f"Expected true or false for {key}")
                value = value == "true"
            if kind == "string" and not isinstance(value, str):
                raise ValueError(f"Expected string for {key}")
        result[name] = value
    return result


class Connector:
    def __init__(self, path, *, readers=None):
        config = read_connector(Path(path))
        registry = {"csv": csv_rows, "jsonl": json_lines, **(readers or {})}
        if config["format"] not in registry:
            raise ValueError(f"Unregistered reader: {config['format']}")
        self.read = registry[config["format"]]
        self.config = config
        if "snapshot" in config and config["snapshot"]["list"] in config["data"]:
            raise ValueError("Snapshot list would overwrite a data field")

    def events(self, stream, *, metadata=None):
        """Validate a whole export before returning any events."""
        config = self.config
        snapshot = config.get("snapshot")
        if snapshot:
            if (not isinstance(metadata, dict) or metadata.get("complete") is not True
                    or type(metadata.get("row_count")) is not int):
                raise ValueError("Snapshot requires complete=true and an integer row_count")
            items = [project(row, snapshot["fields"]) for row in self.read(stream)]
            if not items or len(items) != metadata["row_count"]:
                raise ValueError("Empty snapshot or row_count mismatch")
            rows = [metadata]
        else:
            if metadata is not None:
                raise ValueError("Metadata only applies to snapshots")
            rows = self.read(stream)

        batch = []
        seen = set()
        for index, row in enumerate(rows, 1):
            try:
                envelope = project(row, config["envelope"])
                data = project(row, config["data"])
                if snapshot:
                    data[snapshot["list"]] = items
                encode(data)
                event = Event(**envelope, tenant=config["tenant"], type=config["event"], data=data)
                if event.id in seen:
                    raise ValueError("Repeated event ID within export")
                if batch and event.available < batch[-1].available:
                    raise ValueError("Expected availability order")
                seen.add(event.id)
                batch.append(event)
            except ValueError as exc:
                raise ValueError(f"Record {index}: {exc}") from exc
        if not batch:
            raise ValueError("Empty export")
        return batch

    def send(self, stream, broker, *, metadata=None):
        batch = self.events(stream, metadata=metadata)
        for event in batch:
            broker.send(event)
        return len(batch)


def main(argv):
    parser = argparse.ArgumentParser(prog="sensors connect", description="Convert a bounded export to JSON Lines")
    parser.add_argument("mapping", type=Path)
    parser.add_argument("--metadata", type=Path, help="Snapshot metadata JSON file")
    args = parser.parse_args(argv)
    try:
        meta = json.loads(args.metadata.read_text(encoding="utf-8"), object_pairs_hook=unique) if args.metadata else None
        events = Connector(args.mapping).events(sys.stdin, metadata=meta)
    except (ValueError, ImportError, OSError, csv.Error) as exc:
        parser.error(str(exc))
    for event in events:
        print(encode(asdict(event)))
