from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from business_sensors import Runtime, backtest, load_sensor
from business_sensors.core import DAY
from packs.dora.supplier_drift.supplier_context import PACK, scenario, verify


def routine(question, evidence):
    return {"reviews": [{"id": "mortgage-offers", "impact": "routine", "reason": "Optional"}]}


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("jsonschema"),
                     "install the yaml extra")
class Signals(unittest.TestCase):
    def setUp(self):
        self.spec = load_sensor(PACK / "sensor.yaml")
        self.events = scenario()
        self.base, self.catalogue, self.usage, self.dept, self.app, self.cost, self.portal, self.loss = self.events

    def test_scenario_replay(self):
        records = json.loads((PACK / "fixtures/signal-answers.json").read_text())
        result = backtest(self.spec, self.events + [self.loss], records=records)
        verify(result["trace"], result["findings"])
        self.assertEqual(result["requests"], 7)
        self.assertEqual(result["counts"], dict(quiet=6, open=1, remind=1))
        self.assertNotIn("fallback_available", result["findings"][0]["details"]["signals"])

    def test_usage_gate_and_privacy(self):
        calls = []

        def capture(q, e):
            calls.append(e)
            return routine(q, e)

        with Runtime([self.spec], model=capture) as host:
            host.ingest(self.base)
            host.ingest(self.catalogue)
            below = replace(self.usage, id="small", occurred=self.usage.occurred-1,
                            data=dict(self.usage.data, current_users=4, net_new=2))
            self.assertFalse(host.ingest(below)[0]["requests"])
            self.usage.data["actor"] = "never forward"
            self.assertEqual(host.ingest(self.usage)[0]["status"], "quiet")
        self.assertEqual(len(calls), 2)
        self.assertNotIn("never forward", json.dumps(calls))
        self.assertNotIn("internal-reports", json.dumps(calls[1]))
        self.assertEqual(calls[1]["metrics"]["users"]["after"], 5)

    def test_independent_lost_fallback_and_recovery(self):
        with Runtime([self.spec], model=routine) as host:
            host.ingest(self.base)
            host.ingest(self.catalogue)
            decision = host.ingest(self.loss)[0]
            self.assertEqual(decision["details"]["gaps"][0]["basis"], "fallback_lost")
            recovery = replace(self.loss, id="recovered", data=dict(self.loss.data, before=False, after=True),
                               occurred=self.loss.occurred+1, available=self.loss.available+1)
            self.assertFalse(host.ingest(recovery)[0]["requests"])
            follow = replace(self.app, occurred=recovery.occurred+1, available=recovery.available+1)
            self.assertEqual(host.ingest(follow)[0]["status"], "quiet")

    def test_unmapped_and_unavailable(self):
        with Runtime([self.spec]) as host:
            host.ingest(self.base)
            result = host.ingest(self.usage)[0]["details"]
            self.assertEqual(result["gaps"][0]["basis"], "unmapped_workflow")
            self.assertEqual(result["model_status"], "unavailable")
            self.assertIsNone(result["dependency_event"])
        with Runtime([self.spec]) as host:
            self.assertEqual(host.ingest(self.usage)[0]["details"]["gaps"][0]["basis"], "missing_assessment")

    def test_restart_expiry_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "d39.db")
            with Runtime([self.spec], db, model=routine) as host:
                host.ingest(self.base)
                host.ingest(self.catalogue)
                host.ingest(self.usage)
                host.ingest(replace(self.dept, tenant="elsewhere"))
                host.ingest(replace(self.dept, id="other", entity="another supplier"))
                host.ingest(replace(self.dept, id="mismatch", data=dict(self.dept.data, workflow="other")))
            with Runtime([self.spec], db) as host:
                result = host.ingest(self.app)[0]["details"]
                self.assertEqual(set(result["signals"]), {"users", "applications"})
                late = replace(self.cost, occurred=self.app.occurred+31*DAY, available=self.app.available+31*DAY)
                self.assertEqual(set(host.ingest(late)[0]["details"]["signals"]), {"spend_cents"})

    def test_bad_metrics_and_redelivery(self):
        with Runtime([self.spec], model=routine) as host:
            for i, patch in enumerate([{"current_users": True}, {"net_new": 4}, {"workflow": ""}]):
                bad = replace(self.usage, id=str(i), data=dict(self.usage.data, **patch))
                self.assertEqual(host.ingest(bad)[0]["status"], "unknown")
            host.ingest(self.usage)
            self.assertFalse(host.ingest(replace(self.usage, id="repeated"))[0]["requests"])
            conflict = replace(self.usage, id="conflict", data=dict(self.usage.data, current_users=6, net_new=4))
            self.assertEqual(host.ingest(conflict)[0]["status"], "unknown")
            stale = replace(self.dept, available=self.dept.available+31*DAY)
            self.assertEqual(host.ingest(stale)[0]["status"], "unknown")

    def test_config_compatibility_and_collision(self):
        import yaml
        doc = yaml.safe_load((PACK / "sensor.yaml").read_text())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "legacy.yaml"
            doc["signals"]["usage"] = doc["input"]["assessment"]
            path.write_text(yaml.safe_dump(doc))
            with self.assertRaises(ValueError):
                load_sensor(path)
            del doc["signals"]
            path.write_text(yaml.safe_dump(doc))
            self.assertEqual(len(load_sensor(path).topics), 2)
