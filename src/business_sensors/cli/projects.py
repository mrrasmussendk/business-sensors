"""Portable, data-only projects. Never execute code from a pack directory."""
import json
from pathlib import Path
import re

from ..backtesting.replay import Variant, compare
from ..core import Event
from ..extensions.declarative import load_sensor
from ..extensions.registry import installed_registry

SAMPLE_DROPS = (5, 65)
JSON_INDENT = 2
STARTER = """api: sensors/v1
name: {name}
input:
  event: usage.changed
  fields:
    drop_percent: {{type: integer, min: 0, max: 100}}
when:
  all:
    - {{field: drop_percent, op: gte, value: 50}}
output:
  issue: usage-drop
  severity: 2
  summary: Review the change in usage.
"""


def project_path(value):
    path = Path(value)
    relative = Path("packs") / path
    if not path.exists() and (relative / "sensor.yaml").is_file():
        return relative
    return path if path.exists() else installed_registry().locate(value)


def scaffold(name):
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", name):
        raise ValueError("Choose a lowercase sensor name without path separators")
    root = Path(name)
    root.mkdir()
    fixtures = root / "fixtures"
    fixtures.mkdir()
    (root / "sensor.yaml").write_text(STARTER.format(name=name), encoding="utf-8")
    rows = [dict(id=str(n), type="usage.changed", tenant="sample", entity=name,
                 occurred=n, available=n, data={"drop_percent": drop})
            for n, drop in enumerate(SAMPLE_DROPS, 1)]
    (fixtures / "events.jsonl").write_text("".join(json.dumps(r)+"\n" for r in rows))
    (root / "README.md").write_text(
        f"# {name}\n\nRun `sensors simulate {name}` from the parent directory. "
        "Expect one quiet event and one finding.\n")
    return root


def read_events(path: Path):
    with path.open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield Event(**json.loads(line))


def read_answers(path: Path | None, override: Path | None):
    if override:
        return json.loads(override.read_text())
    if path is None:
        return {}
    return json.loads(path.read_text()) if path.exists() else {}


def evaluate(args):
    root = project_path(args.program)
    manifest = root / "sensor.yaml" if root.is_dir() else root
    fixtures = manifest.parent / "fixtures"
    events = args.events or fixtures / "events.jsonl"
    records = read_answers(fixtures / "answers.json", args.records)
    roster = None
    if args.population:
        rows = json.loads(args.population.read_text())
        roster = {(r["tenant"], r["entity"]): r["positive"] for r in rows}
        if len(rows) != len(roster):
            raise ValueError("Duplicate population row")
    baseline = Variant(load_sensor(manifest), records, args.model_id, args.cost_per_call_micros)
    if args.against:
        other = project_path(args.against)
        rule = other / "sensor.yaml" if other.is_dir() else other
        saved = read_answers(rule.parent / "fixtures/answers.json", args.against_records)
        candidate = Variant(load_sensor(rule), saved, args.against_model_id, args.cost_per_call_micros)
        return compare(dict(baseline=baseline, candidate=candidate), read_events(events), roster, args.cutoff)
    return baseline.run(read_events(events), roster, args.cutoff)


def offline(args):
    if args.live or args.database:
        raise ValueError("Simulation and backtesting are offline")
    report = evaluate(args)
    if args.mode == "backtest":
        print(json.dumps(report, indent=JSON_INDENT))
        return
    print(json.dumps(report["counts"], sort_keys=True))
    for row in report["findings"]:
        print(row["entity"], row["event"], row["summary"])
