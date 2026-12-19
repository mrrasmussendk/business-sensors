"""Filesystem discovery is separate from sensor compilation."""
import json
from pathlib import Path


def read_schema(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def discover(root: Path):
    flat = {p for p in root.iterdir() if p.is_file() and p.suffix.lower() in (".yaml", ".yml")}
    nested = {p for p in root.glob("*/sensor.yaml") if p.is_file()}
    return flat | nested
