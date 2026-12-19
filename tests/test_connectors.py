from dataclasses import replace
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from business_sensors import Runtime, load_sensor
from business_sensors.connectors import Connector
from examples.pdf_usage import compare, HERE


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("jsonschema"),
                     "install the yaml extra")
class Connectors(unittest.TestCase):
    def setUp(self):
        self.csv = Connector(HERE / "pdf.yaml")
        with (HERE / "pdf.csv").open(newline="") as stream:
            self.rows = self.csv.events(stream)
        self.args = dict(tenant="demo-bank", agreement="DocCloud:agreement-42:pdf",
                         workflow="mortgage-offers", end=1776038400, as_of=1776038460, complete=True)

    def test_usage_and_trigger(self):
        out = compare(self.rows, **self.args)
        self.assertEqual(out.data, dict(workflow="mortgage-offers", previous_users=2,
                                        current_users=5, net_new=3))
        with Runtime([load_sensor(HERE / "growth.yaml")]) as host:
            self.assertEqual(host.ingest(out)[0]["status"], "open")
            self.assertEqual(host.ingest(out), [])

    def test_scope_and_boundaries(self):
        row = self.rows[3]
        rows = [row, replace(row, tenant="elsewhere"), replace(self.rows[6], entity="different"),
                replace(self.rows[7], occurred=self.args["end"], available=self.args["end"]),
                replace(self.rows[8], available=self.args["as_of"]+1)]
        self.assertEqual(compare(rows, **self.args).data["current_users"], 1)
        self.args["complete"] = False
        with self.assertRaises(ValueError):
            compare(rows, **self.args)

    def test_snapshot(self):
        meta = json.loads((HERE / "inventory.json").read_text())
        connector = Connector(HERE / "inventory.yaml")
        raw = (HERE.parents[1] / "packs/dora/supplier_drift/fixtures/inventory.csv").read_text()
        self.assertEqual(len(connector.events(io.StringIO(raw), metadata=meta)[0].data["functions"]), 2)
        for patch in ({"complete": False}, {"row_count": 1}, {"row_count": True}):
            with self.assertRaises(ValueError):
                connector.events(io.StringIO(raw), metadata={**meta, **patch})

    def test_batch_before_send(self):
        raw = (HERE / "pdf.csv").read_text()
        for bad in [raw.replace("p12,", "p1,"), raw.rstrip()[:-4]+"maybe",
                    raw.replace("request_id,", "agreement,"), raw+"partial\n"]:
            broker = Mock()
            with self.assertRaises(ValueError):
                self.csv.send(io.StringIO(bad), broker)
            broker.send.assert_not_called()

    def test_ticket_projection(self):
        connector = Connector(HERE / "tickets.yaml")
        broker = Mock()
        with (HERE / "tickets.jsonl").open() as stream:
            self.assertEqual(connector.send(stream, broker), 5)
        self.assertNotIn("private_field", broker.send.call_args.args[0].data)
        with self.assertRaises(ValueError):
            connector.events(io.StringIO('{"ticket":"a","ticket":"b"}'))

    def test_explicit_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.yaml"
            path.write_text((HERE / "tickets.yaml").read_text().replace("format: jsonl", "format: custom"))
            with self.assertRaises(ValueError):
                Connector(path)
            reader = Connector(path, readers={"custom": lambda rows: rows})
            rows = [json.loads(line) for line in (HERE / "tickets.jsonl").read_text().splitlines()]
            self.assertEqual(reader.events(rows)[1].id, "INC-104")
