import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from business_sensors import Event, Runtime, load_sensor, load_sensors, backtest
from business_sensors.adapters import adapter, langchain, haystack

DATA = Path(__file__).resolve().parents[1] / "examples"
RULES = DATA / "sensors"


def usage(drop, key="u"):
    return Event(key, "usage.changed", "demo", "A", 5, 5, {"drop_percent": drop})


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("jsonschema"),
                     "install the yaml extra")
class Rules(unittest.TestCase):
    def setUp(self):
        self.spec = load_sensor(RULES / "retention.yaml")
        self.ticket = Event("t", "ticket.opened", "demo", "A", 1, 1,
                            {"text": "cancel", "secret": "excluded"})

    def test_replay(self):
        events = [Event(**json.loads(line)) for line in (DATA / "events.jsonl").read_text().splitlines()]
        report = backtest(self.spec, events, records=json.loads((DATA / "answers.json").read_text()))
        self.assertEqual(report["requests"], 4)
        self.assertEqual([f["severity"] for f in report["findings"]], [2, 3])
        self.assertEqual(report["counts"], dict(open=1, quiet=2, suppressed=1, escalate=1))

    def test_folder_and_data_quality(self):
        with Runtime(load_sensors(RULES)) as host:
            for i, bad in enumerate([False, "40", 101, -1, None]):
                self.assertEqual([r["status"] for r in host.ingest(usage(bad, str(i)))],
                                 ["unknown", "unknown"])
            self.assertEqual([r["status"] for r in host.ingest(usage(100))], ["open", "unknown"])
            self.assertEqual(host.pending()[0]["issue"], "inactive")

    def test_gate_and_scope(self):
        calls = []
        def check(payload):
            calls.append(payload["evidence"])
            return '{"risk":"none"}'
        with Runtime([self.spec], model=adapter(check)) as host:
            host.ingest(Event("x", "ticket.opened", "other", "A", 1, 1, {"text": "wrong"}))
            self.assertEqual(host.ingest(usage(42, "first"))[0]["status"], "unknown")
            host.ingest(Event("n", "ticket.opened", "demo", "A", 1, 5, self.ticket.data))
            host.ingest(usage(39, "low"))
            self.assertFalse(calls)
            self.assertEqual(host.ingest(usage(40))[0]["status"], "quiet")
            self.assertEqual(calls, [{"notes": ["cancel"]}])
            self.assertFalse(host.pending())

    def test_fail_closed(self):
        for result in [{"risk": "uncertain"}, {"risk": []}, {}, "bad json", None]:
            with Runtime([self.spec], model=adapter(lambda _: result)) as host:
                host.ingest(self.ticket)
                self.assertEqual(host.ingest(usage(50))[0]["status"], "unknown")
                self.assertFalse(host.pending())

    def test_rejected_configs(self):
        raw = (RULES / "inactive.yaml").read_text()
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "rule.yaml"
            for bad in [raw + "name: duplicate", raw + "typo: 1", raw.replace("v1", "v2"),
                        raw.replace("field: drop_percent", "field: missing"),
                        raw.replace("eq", "eval"), raw.replace("value: 100", "value: true"),
                        raw.replace("severity: 1", "severity: 1.0"),
                        "!!python/object/apply:os.system ['false']", "x: &x [*x]"]:
                p.write_text(bad)
                with self.assertRaises(ValueError, msg=bad):
                    load_sensor(p)
            p.write_text(raw)
            (p.parent / "other.yml").write_text(raw)
            with self.assertRaises(ValueError):
                load_sensors(tmp)

    def test_framework_contracts(self):
        class Fake:
            def invoke(self, payload):
                return {"risk": "critical"}

            def run(self, inputs):
                return {"judge": {"result": self.invoke(inputs["judge"])}}

        for model in [langchain(Fake()), haystack(Fake(), component="judge", output="judge")]:
            with Runtime([self.spec], model=model) as host:
                host.ingest(self.ticket)
                self.assertEqual(host.ingest(usage(60))[0]["severity"], 3)
