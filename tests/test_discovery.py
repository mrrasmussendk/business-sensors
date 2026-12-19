import json
import os
import runpy
import sys
import unittest
from dataclasses import replace
from io import StringIO
from unittest.mock import Mock, patch

from business_sensors import Event, Runtime, Unavailable, backtest, load_sensor
from business_sensors_dora.discovery import demo
from business_sensors_dora.discovery.catalog import MAX_BYTES, MAX_DOCUMENTS, encode, rank


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.spec = load_sensor(demo.ROOT / "sensor.yaml")
        self.raw = Event(**json.loads((demo.FIXTURES / "changes.jsonl").read_text().splitlines()[0]))
        self.source = demo.Sample().read()
        self.rows = self.source["incident-reviews"]
        self.first = self.rows[0]
        self.records = json.loads((demo.FIXTURES / "answers.json").read_text())

    def snapshot(self):
        reader = Mock()
        reader.read.return_value = self.source
        return self.spec.capture(self.raw, reader)

    def verify_closed(self, event):
        with Runtime([self.spec], records=self.records) as host:
            finding, = host.ingest(event)
            self.assertEqual(finding["details"]["decision"], "uncertain")
            self.assertEqual(finding["requests"], [])

    def test_scoped_before_inference(self):
        now = self.raw.available
        for change in (dict(tenant="other"), dict(status="draft"), dict(published=now+1), dict(expires=now)):
            self.rows.append(dict(self.first, **change, text="hidden"))
        self.source["private"] = [dict(self.first, text="hidden")]
        event = self.snapshot()
        self.assertNotIn("hidden", encode(event.data))
        self.assertEqual(len(rank(event, self.spec.collections)), 5)

    def test_boundary_and_sorting(self):
        self.first.update(published=self.raw.available, expires=self.raw.available+1)
        event = self.snapshot()
        self.rows.reverse()
        self.assertEqual(self.snapshot(), event)
        self.assertIn(self.first, event.data["catalog"]["incident-reviews"])
        rows = rank(event, self.spec.collections)
        self.assertEqual([(r["service"], r["score"]) for r in rows[:2]], [("payments", 2), ("ledger", 2)])
        self.assertEqual(next(r["score"] for r in rows if r["service"] == "mortgages"), 0)

    def test_lexical_rank(self):
        self.raw = replace(self.raw, data=dict(procedure="Increase DATABASE capacity immediately"))
        self.assertEqual(rank(self.snapshot(), self.spec.collections)[0]["score"], 5)

    def test_bad_windows(self):
        for start, end in ((-1, 1), (False, 1), (1, "later"), (1, 1)):
            self.first.update(published=start, expires=end)
            self.verify_closed(self.snapshot())
        self.first.update(published=0, expires=self.raw.available+1)
        self.assertIn("catalog", self.snapshot().data)

    def test_scope_and_integrity(self):
        event = self.snapshot()
        self.verify_closed(replace(event, tenant="different"))
        self.verify_closed(replace(event, data=dict(event.data, procedure="new text")))
        self.rows.append(self.first)
        self.verify_closed(self.snapshot())
        self.source.pop("risk-decisions")
        self.verify_closed(self.snapshot())

    def test_limits(self):
        self.rows.extend(dict(self.first, id=str(i)) for i in range(MAX_DOCUMENTS-5))
        self.assertEqual(len(rank(self.snapshot(), self.spec.collections)), MAX_DOCUMENTS)
        self.rows.append(dict(self.first, id="extra"))
        self.verify_closed(self.snapshot())

    def test_exact_payload_size(self):
        data = self.snapshot().data
        data.pop("fingerprint")
        self.first["text"] += "x" * (MAX_BYTES - len(encode(data).encode()))
        self.assertIn("fingerprint", self.snapshot().data)
        self.first["text"] += "x"
        self.verify_closed(self.snapshot())

    def test_bad_documents(self):
        for row in (None, dict(self.first, extra="secret"), dict(self.first, text=" ")):
            self.rows[0] = row
            self.verify_closed(self.snapshot())
        self.source = []
        self.verify_closed(self.snapshot())

    def test_unavailable_and_bad_inputs(self):
        reader = Mock()
        reader.read.side_effect = Unavailable("offline")
        self.verify_closed(self.spec.capture(self.snapshot(), reader))
        with self.assertRaises(ValueError):
            self.spec.capture(replace(self.raw, type="unrelated"), reader)
        self.raw.data["dependencies"] = "ledger"
        self.verify_closed(self.snapshot())

    def test_invalid_selection(self):
        for selection in ([], ["missing"], "INC-2045", [1], ["fake"], ["OPS-18"]*2,
                          ["INC-2045", "OPS-18", "INC-1023", "RISK-9"]):
            model = Mock(return_value=dict(ids=selection))
            with Runtime([self.spec], model=model) as host:
                finding, = host.ingest(self.snapshot())
                self.assertEqual(finding["details"]["decision"], "uncertain")
                self.assertEqual(model.call_count, 1)

    def test_new_id_no_config_change_and_mixed_verdicts(self):
        self.first["id"] = "NEW"
        gap = dict(decision="gap", lesson_quote="loan payout", procedure_quote="retry")
        select = dict(ids=["OPS-18", "NEW", "INC-1023"])
        model = Mock(side_effect=[select, {}, gap, dict(gap, decision="consistent")])
        with Runtime([self.spec], model=model) as host:
            result, = host.ingest(self.snapshot())
        self.assertEqual(result["severity"], 2)
        matches = result["details"]["matches"]
        self.assertEqual([m["decision"] for m in matches], ["uncertain", "gap", "uncertain"])
        self.assertEqual(matches[1]["lesson_id"], "NEW")

    def test_replay_frozen_after_source_change(self):
        event = self.snapshot()
        self.first["text"] = "later edit"
        report = backtest(self.spec, [event], records=self.records)
        self.assertEqual(report["requests"], 3)
        self.assertEqual(report["findings"][0]["details"]["decision"], "gap")
        self.assertEqual(backtest(self.spec, [self.snapshot()], records=self.records)["findings"][0]["severity"], 1)

    def test_capture_cli(self):
        with patch.dict(os.environ, OPENLORE_ORIGIN="http://localhost:8080"), patch.object(demo, "OpenLore") as reader:
            reader.return_value.read.return_value = self.source
            with patch.object(sys, "stdin", StringIO((demo.FIXTURES / "changes.jsonl").read_text())):
                with patch.object(sys, "argv", ["demo", "--capture"]), patch("sys.stdout", new_callable=StringIO) as out:
                    demo.main()
            self.assertEqual(json.loads(out.getvalue().splitlines()[0])["data"], self.snapshot().data)
            self.assertEqual(reader.call_count, 1)

    def test_demo_entrypoint(self):
        with patch.dict(os.environ, OPENLORE_ORIGIN=""), patch.object(sys, "argv", ["demo"]):
            with patch.dict(sys.modules), patch("sys.stdout", new_callable=StringIO) as log:
                sys.modules.pop(demo.__name__)
                result = runpy.run_module(demo.__name__, run_name="__main__")
            self.assertIn("local catalog", log.getvalue())
            self.assertIn("INC-2045", log.getvalue())
            self.assertEqual(result["Sample"]().read(), self.source)

    def test_no_silent_fallback(self):
        with patch.dict(os.environ, OPENLORE_ORIGIN=""), patch.object(sys, "argv", ["demo", "--capture"]):
            with self.assertRaises(SystemExit):
                demo.main()
        with patch.object(demo.Sample, "read", return_value={}), patch("sys.stdout", StringIO()):
            with self.assertRaisesRegex(SystemExit, "evidence"):
                demo.main()
