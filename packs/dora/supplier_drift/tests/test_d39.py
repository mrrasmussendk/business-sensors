import importlib.util
import io
import json
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from business_sensors import Event, Runtime, Unavailable, backtest, load_sensor, load_sensors
from packs.dora.supplier_drift.supplier_csv import convert

PACK = Path(__file__).resolve().parents[1]


def reply(impact="routine"):
    return {"reviews": [{"id": "mortgage-offers", "impact": impact, "reason": "Test assessment"}]}


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("jsonschema"),
                     "install the yaml extra")
class D39(unittest.TestCase):
    def setUp(self):
        self.spec = load_sensor(PACK / "sensor.yaml")
        self.rows = [Event(**json.loads(line)) for line in (PACK / "fixtures/events.jsonl").read_text().splitlines()]
        self.records = json.loads((PACK / "fixtures/answers.json").read_text())
        self.base, self.first, self.optional, self.required, self.critical, self.approved, self.last = self.rows

    def test_story_and_duplicate_delivery(self):
        report = backtest(self.spec, self.rows + [self.required], records=self.records)
        self.assertEqual(report["counts"], dict(quiet=5, open=1, escalate=1))
        self.assertEqual(report["requests"], 3)
        self.assertEqual([(r["event"], r["severity"]) for r in report["findings"]],
                         [("MAP-3", 2), ("MAP-4", 3)])

    def test_model_cannot_veto_owner_classification(self):
        for result in (reply(), {"reviews": []}, reply("invented"), {"severity": 0}):
            with Runtime([self.spec], model=lambda q, e: result) as host:
                host.ingest(self.base)
                decision = host.ingest(self.critical)[0]
                self.assertEqual(decision["severity"], 3)
                self.assertEqual(decision["details"]["gaps"][0]["basis"], "critical_gap")

    def test_missing_model_and_missing_baseline(self):
        with Runtime([self.spec]) as host:
            first = host.ingest(self.optional)[0]
            self.assertEqual(first["details"]["gaps"][0]["basis"], "missing_assessment")
            self.assertFalse(first["requests"])
            later = host.ingest(replace(self.base, available=self.optional.available + 1))[0]
            self.assertEqual(later["details"]["model_status"], "unavailable")
            self.assertEqual(later["details"]["gaps"][0]["basis"], "uncertain")

    def test_evidence_and_no_cross_tenant_or_arrangement_leak(self):
        self.optional.data["functions"][1]["private"] = "excluded"
        calls = []

        def judge(q, evidence):
            calls.append(evidence)
            return reply()

        with Runtime(load_sensors(PACK.parent), model=judge) as host:
            for e in self.rows[:4]:
                host.ingest(e)
            self.assertEqual(len(calls), 2)
            self.assertNotIn("excluded", json.dumps(calls))
            self.assertIn("optional", calls[1]["previous"]["mortgage-offers"]["use"])
            for other in (replace(self.required, tenant="elsewhere"),
                          replace(self.required, id="other", entity="another-contract")):
                self.assertEqual(host.ingest(other)[0]["details"]["model_status"], "skipped")
            self.assertEqual(len(calls), 2)

    def test_invalid_or_partial_updates_leave_state_intact(self):
        with Runtime([self.spec], records=self.records) as host:
            host.ingest(self.base)
            host.ingest(self.first)
            for i, patch in enumerate([{"complete": False}, {"revision": True},
                                       {"functions": self.first.data["functions"] * 2},
                                       {"revision": 1}]):
                event = replace(self.optional, id=f"invalid-{i}", data={**self.optional.data, **patch})
                self.assertEqual(host.ingest(event)[0]["status"], "unknown")
            self.assertEqual(host.ingest(self.optional)[0]["status"], "quiet")
            self.assertEqual(host.ingest(self.required)[0]["severity"], 2)

    def test_stale_snapshot_and_persistent_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "state.db")
            with Runtime([self.spec], path) as host:
                host.ingest(self.base)
                host.ingest(self.critical)
            with Runtime([self.spec], path) as host:
                stale = replace(self.optional, available=self.critical.available + 1)
                self.assertEqual(host.ingest(stale)[0]["status"], "quiet")
                self.assertEqual(host.ingest(self.approved)[0]["status"], "quiet")
                self.assertEqual(host.ingest(self.last)[0]["status"], "quiet")

    def test_csv_export(self):
        for filename, event in [("approved.csv", self.base), ("inventory.csv", self.critical)]:
            config = dict(tenant=event.tenant, entity=event.entity, event_id=event.id,
                          occurred=event.occurred, available=event.available,
                          revision=event.data["revision"], approved=event is self.base)
            with (PACK / "fixtures" / filename).open() as stream:
                self.assertEqual(convert(stream, **config), event)
            with self.assertRaises(ValueError):
                convert(io.StringIO("id,classification,use\n"), **config)
            with self.assertRaises(Unavailable):
                convert(io.StringIO("id,classification,use\nfoo,invalid,bar\n"), **config)
