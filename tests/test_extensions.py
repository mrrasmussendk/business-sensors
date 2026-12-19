import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from business_sensors import Registry, load_sensor, load_sensors

ROOT = Path(__file__).resolve().parents[1]


def cli(folder, *args):
    return subprocess.run([sys.executable, "-m", "business_sensors", *args],
                          cwd=folder, capture_output=True, text=True)


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("jsonschema"),
                     "install the yaml extra")
class Extensions(unittest.TestCase):
    def test_explicit_registry(self):
        registry = Registry()
        schema = ROOT / "examples/custom_sensor/stock_alert/schema.json"
        registry.register("warehouse/stock-v1", schema, dict)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            registry.register("warehouse/stock-v1", schema, dict)
        with self.assertRaisesRegex(ValueError, "Unknown"):
            registry.resolve("arbitrary.module:run")
        self.assertEqual(load_sensor(schema.with_name("sensor.yaml"), registry=registry)["minimum"], 10)

    def test_catalogue_and_ignored_fixtures(self):
        self.assertEqual(len(load_sensors(ROOT / "packs/dora")), 6)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli(root, "new", "demo").check_returncode()
            (root / "demo/fixtures/ignored.yaml").write_text("bad: yes")
            self.assertEqual(load_sensors(root)[0].name, "demo")
            (root / "duplicate.yaml").write_bytes((root / "demo/sensor.yaml").read_bytes())
            with self.assertRaisesRegex(ValueError, "uniquely"):
                load_sensors(root)

    def test_scaffold_roundtrip_outside_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            cli(tmp, "new", "customer_churn").check_returncode()
            self.assertNotEqual(cli(tmp, "new", "customer_churn").returncode, 0)
            self.assertNotEqual(cli(tmp, "new", "../outside").returncode, 0)
            cli(tmp, "validate", "customer_churn").check_returncode()
            demo = cli(tmp, "simulate", "customer_churn")
            self.assertIn("usage-drop", cli(tmp, "backtest", "customer_churn").stdout)
            self.assertIn("Review the change", demo.stdout)
            self.assertNotEqual(cli(tmp, "backtest", "customer_churn", "--live").returncode, 0)

    def test_all_packs_replay_offline(self):
        for case, count in (("customer_impact", 3), ("recurring_incidents", 1),
                            ("recovery_testing", 7), ("supplier_drift", 2), ("discovery", 2)):
            result = cli(ROOT, "backtest", "dora/" + case)
            result.check_returncode()
            report = json.loads(result.stdout)
            self.assertEqual(len(report["findings"]), count)
            self.assertNotIn("unknown", report["counts"])
