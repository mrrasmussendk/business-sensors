"""Compile data-only v1 rules to the same Sensor used by Python programs."""
import json
import operator
from pathlib import Path

from .core import DAY, Finding, Unavailable, encode, sensor

OPS = {"eq": operator.eq, "ne": operator.ne, "gt": operator.gt,
       "gte": operator.ge, "lt": operator.lt, "lte": operator.le}
TYPES = {"integer": (int,), "number": (int, float), "string": (str,), "boolean": (bool,)}


def _read(path, *, connector=False):
    try:
        import yaml
        from jsonschema import Draft202012Validator, validators
    except ImportError as exc:
        raise ImportError("Install business-sensors[yaml] to load rules") from exc

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            seen = set()
            for key, _ in node.value:
                name = self.construct_object(key)
                if not isinstance(name, str) or name in seen:
                    raise ValueError(f"Expected unique string key at line {key.start_mark.line + 1}")
                seen.add(name)
            return super().construct_mapping(node, deep)

        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                raise ValueError("YAML aliases are unsupported")
            return super().compose_node(parent, index)

    try:
        doc = yaml.load(path.read_text(encoding="utf-8"), Loader=Loader)
        encode(doc)  # Only finite JSON values
    except (yaml.YAMLError, TypeError, RecursionError) as exc:
        raise ValueError(f"Invalid YAML or non-JSON value: {exc}") from exc
    api = doc.get("api") if isinstance(doc, dict) else None
    filename = "sensor.schema.json"
    if api == "dora/d11-v1":
        filename = "d11.schema.json"
    elif api == "dora/impact-v1":
        filename = "impact.schema.json"
    elif api == "dora/d37-v1":
        filename = "d37.schema.json"
    elif api == "dora/d39-v1":
        filename = "d39.schema.json"
    if connector:
        filename = "connector.schema.json"
    schema = json.loads(Path(__file__).with_name(filename).read_text())
    # JSON Schema normally accepts 1.0 as an integer, unlike our Python runtime.
    checker = Draft202012Validator.TYPE_CHECKER.redefine("integer", lambda _, v: type(v) is int)
    validator = validators.extend(Draft202012Validator, type_checker=checker)(schema)
    error = next(validator.iter_errors(doc), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    return doc


def _compile(doc):
    fields = doc["input"]["fields"]
    for name, spec in fields.items():
        if "min" in spec and "max" in spec and spec["min"] > spec["max"]:
            raise ValueError(f"Invalid bounds for {name}")
    mode, checks = next(iter(doc["when"].items()))
    combine = all if mode == "all" else any
    judge = doc.get("judge", {})
    selected = judge.get("fields", [])
    history = judge.get("history", {})
    if set(selected) - fields.keys() or set(selected) & history.keys():
        raise ValueError("Judge fields must be declared and distinct from history aliases")
    for check in checks:
        field = check["field"]
        if field not in fields:
            raise ValueError(f"Undeclared input field {field}")
        kind = fields[field]["type"]
        if type(check["value"]) not in TYPES[kind]:
            raise ValueError(f"Expected {kind} comparison for {field}")
        if kind in ("boolean", "string") and check["op"] not in ("eq", "ne"):
            raise ValueError(f"Expected eq or ne for {field}")
    output = doc["output"]

    @sensor(doc["name"], doc["input"]["event"], version=doc.get("version", "1"),
            cooldown=doc.get("cooldown_seconds", 7 * DAY), daily_calls=doc.get("daily_calls", 20))
    def observe(event, ctx):
        for name, spec in fields.items():
            value = event.data.get(name)
            if (type(value) not in TYPES[spec["type"]]
                    or ("min" in spec and value < spec["min"])
                    or ("max" in spec and value > spec["max"])):
                raise Unavailable(f"Missing or invalid field: {name}")
        if not combine(OPS[c["op"]](event.data[c["field"]], c["value"]) for c in checks):
            return
        severity = output["severity"]
        if judge:
            evidence = {k: event.data[k] for k in selected}
            for alias, source in history.items():
                rows = ctx.history(source["event"], days=source["days"], limit=source["limit"])
                values = [r.data.get(source["field"]) for r in rows]
                if not values or any(type(v) not in (str, int, float, bool)
                                     or isinstance(v, str) and not v.strip() for v in values):
                    raise Unavailable(f"Missing or invalid history: {alias}")
                evidence[alias] = values
            label = ctx.investigate(judge["question"], evidence).get(judge["result"])
            if not isinstance(label, str) or label not in severity:
                raise Unavailable("Unrecognized judgment")
            severity = severity[label]
            if severity == 0:
                return
        return Finding(output["issue"], severity, output["summary"])

    return observe


def load_sensor(path):
    """Load one YAML rule and report configuration errors before consuming events."""
    try:
        doc = _read(Path(path))
        if doc["api"] == "dora/d11-v1":
            from .d11 import compile_sensor
            return compile_sensor(doc)
        if doc["api"] == "dora/impact-v1":
            from .impact import compile_sensor
            return compile_sensor(doc)
        if doc["api"] == "dora/d37-v1":
            from .d37 import compile_sensor
            return compile_sensor(doc)
        if doc["api"] == "dora/d39-v1":
            from .d39 import compile_sensor
            return compile_sensor(doc)
        return _compile(doc)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def load_sensors(path):
    """Load one file or all top-level YAML files in deterministic filename order."""
    root = Path(path)
    if not root.is_dir():
        return [load_sensor(root)]
    specs = [load_sensor(p) for p in sorted(root.iterdir())
             if p.is_file() and p.suffix.lower() in (".yaml", ".yml")]
    if not specs or len({s.name for s in specs}) != len(specs):
        raise ValueError(f"{root}: expected one or more uniquely named sensors")
    return specs
