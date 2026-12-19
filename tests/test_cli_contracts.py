"""In-process CLI checks for dispatch, input validation and fixture resolution."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from business_sensors import Event, Registry, Runtime, load_sensor, load_sensors
from business_sensors.cli.main import main
from business_sensors.cli.projects import project_path
from business_sensors.connectors import Connector
from business_sensors.extensions.declarative import _compile

try:
    import yaml
except ImportError:
    raise unittest.SkipTest("Install the yaml extra")


ROOT = Path(__file__).resolve().parents[1]
RULES = ROOT / "examples/sensors"


def invoke(*args):
    out = StringIO()
    with patch("sys.argv", ["sensors",*args]), patch("sys.stdin",StringIO()), redirect_stdout(out):
        main()
    return out.getvalue()


class CommandContracts(unittest.TestCase):
    def test_validate_and_replay(self):
        manifest = str(RULES / "inactive.yaml")
        self.assertIn("adoption v1", invoke("validate",manifest))
        self.assertEqual(json.loads(invoke("replay",manifest))["findings"],[])
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            invoke("replay",manifest,"--database","invalid.db")
        self.assertIn("trace",json.loads(invoke("replay","examples.retention:retention")))

    def test_qualified_pack(self):
        self.assertEqual(project_path("dora/customer_impact"),Path("packs/dora/customer_impact"))
        self.assertEqual(project_path("packs/dora"),Path("packs/dora"))
        self.assertEqual(project_path("no-such-pack"),Path("no-such-pack"))
        line = invoke("simulate","dora/customer_impact").splitlines()[0]
        self.assertEqual(line, '{"escalate": 2, "open": 1, "quiet": 6}')

    def test_registry_is_scoped(self):
        with self.assertRaisesRegex(ValueError,"Unknown sensor API"):
            load_sensors(RULES,registry=Registry())
        reg = Registry()
        folder = ROOT / "packs/dora/customer_impact"
        reg.add_pack("impact",folder)
        self.assertEqual(reg.locate("impact"),folder)
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            reg.add_pack("impact",folder)

    def test_parser_error_position(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)/"bad.yaml"
            target.write_text("api: sensors/v1\napi: sensors/v1\n")
            with self.assertRaisesRegex(ValueError,"line 2"):
                load_sensor(target)

    def test_inclusive_minimum_and_multiple_checks(self):
        rule = yaml.safe_load((RULES/"inactive.yaml").read_text())
        rule["input"]["fields"]["drop_percent"]["max"] = 0
        rule["when"]["all"].append(dict(field="drop_percent",op="eq",value=0))
        event = Event("case","usage.changed","org","team",0,0,{"drop_percent":0})
        with Runtime([_compile(rule)]) as host:
            self.assertEqual(host.ingest(event)[0]["status"],"quiet")
        rule["when"]["any"] = rule["when"].pop("all")
        with Runtime([_compile(rule)]) as host:
            self.assertEqual(host.ingest(event)[0]["status"],"open")

    def test_history_alias_restrictions(self):
        rule = yaml.safe_load((RULES/"retention.yaml").read_text())
        rule["judge"]["fields"] = ["drop_percent"]
        history = rule["judge"]["history"]
        history["drop_percent"] = history.pop("notes")
        with self.assertRaisesRegex(ValueError,"distinct"):
            _compile(rule)

    def test_simultaneous_deliveries_are_ordered_by_input(self):
        folder = ROOT/"examples/connectors"
        connector = Connector(folder/"tickets.yaml")
        row = json.loads((folder/"tickets.jsonl").read_text().splitlines()[0])
        data = "\n".join(json.dumps(dict(row,ticket=k)) for k in ("z","a"))
        self.assertEqual([e.id for e in connector.events(StringIO(data))],["z","a"])


class ReplaySelection(unittest.TestCase):
    def test_replay_rejects_multiple_sensors(self):
        with redirect_stderr(StringIO()) as err, self.assertRaises(SystemExit):
            invoke("replay",str(RULES))
        self.assertIn("one sensor",err.getvalue())

    def test_existing_file_takes_precedence_over_import_syntax(self):
        with tempfile.TemporaryDirectory() as folder:
            rule = Path(folder)/"account:usage.yaml"
            rule.write_bytes((RULES/"inactive.yaml").read_bytes())
            self.assertEqual(json.loads(invoke("replay",str(rule)))["trace"], [])
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            invoke("validate","examples.retention:retention")

    def test_invalid_prior_note_is_never_sent_to_model(self):
        spec = load_sensor(RULES/"retention.yaml")
        for text in ("   ",None):
            with Runtime([spec]) as host:
                host.ingest(Event("ticket","ticket.opened","org","account",1,1,dict(text=text)))
                trigger = Event("use","usage.changed","org","account",2,2,dict(drop_percent=50))
                result = host.ingest(trigger)[0]
                self.assertEqual(result["requests"],[])
                self.assertIn("invalid history",result["reason"])
