import importlib.util
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
import unittest

from business_sensors import ChatModel, Event, Runtime, Unavailable, backtest, load_sensor
from packs.dora.recurring_incidents.sensor import cutoff, evaluate, partition

PACK = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("jsonschema"),
                     "install the yaml extra")
class D11(unittest.TestCase):
    def setUp(self):
        import yaml
        self.t = yaml.safe_load((PACK / "sensor.yaml").read_text())["thresholds"]
        self.spec = load_sensor(PACK / "sensor.yaml")
        self.records = json.loads((PACK / "fixtures/answers.json").read_text())
        self.rows = [Event(**json.loads(line)) for line in (PACK / "fixtures/events.jsonl").read_text().splitlines()]
        self.a, self.b = self.rows[1], self.rows[3]
        self.base = self.rows[-1].data

    def assess(self):
        return evaluate([self.a, self.b], self.base, self.t)

    def test_replay_and_duplicate(self):
        report = backtest(self.spec, self.rows + [self.rows[-1]], records=self.records)
        self.assertEqual(report["requests"], 1)
        self.assertEqual(report["counts"], {"open": 1})
        hit = report["findings"][0]["details"]["groups"][0]
        self.assertEqual(hit["totals"]["clients"], 11)
        self.assertEqual(hit["totals"]["cost_cents"], 10600000)
        self.assertEqual(set(hit["ids"]), {"INC-104", "INC-387"})

    def test_exact_boundaries(self):
        self.b.data.update(clients=["C7","C8","C9","C10"], cost_cents=4500000)
        for row in [self.a, self.b]:
            row.data.update(duration=43200, downtime=3600)
        self.assertFalse(any(self.assess()["categories"].values()))
        self.a.data["duration"] += 1
        self.assertTrue(self.assess()["categories"]["9(3)"])
        self.a.data.update(duration=43200, downtime=3601)
        self.assertTrue(self.assess()["categories"]["9(3)"])
        self.b.data["cost_cents"] += 1
        self.assertTrue(self.assess()["major"])

    def test_category_not_subcriteria(self):
        self.a.data.update(counterparts=["1","2","3","4"], relevant_party=True,
                           transactions={"1":1000001}, cost_cents=0)
        self.b.data["transactions"] = {"1":1000001}
        self.assertEqual(self.assess()["totals"]["transactions"], 1)
        self.assertFalse(self.assess()["major"])
        self.b.data["transactions"]["1"] += 1
        with self.assertRaises(Unavailable):
            self.assess()

    def test_critical_gate_and_access(self):
        self.a.data["critical_service"] = self.b.data["critical_service"] = False
        self.assertFalse(self.assess()["major"])
        self.a.data.update(critical_service=True, access_9_5_b=True, clients=[], cost_cents=0)
        self.assertFalse(any(self.assess()["categories"].values()))
        self.assertTrue(self.assess()["major"])

    def test_other_categories(self):
        self.a.data.update(clients=[], cost_cents=0, states=["SE"], reputation=True,
                           adverse_data_impact=True, likely_over_100k=True)
        self.assertEqual({k for k, v in self.assess()["categories"].items() if v},
                         {"9(2)", "9(4)", "9(5)(a)", "9(6)"})

    def test_calendar_month_clipping(self):
        def epoch(date):
            return int(datetime.fromisoformat(date).replace(tzinfo=timezone.utc).timestamp())
        self.assertEqual(cutoff(epoch("2024-08-31"), 6), epoch("2024-02-29"))
        self.assertEqual(cutoff(epoch("2025-08-31"), 6), epoch("2025-02-28"))

    def test_scope_and_insufficient_history(self):
        report = backtest(self.spec, [self.a, self.rows[-1]])
        self.assertEqual(report["requests"], 0)
        self.base["in_scope"] = False
        self.assertEqual(backtest(self.spec, self.rows)["counts"], {"quiet": 1})
        self.base["in_scope"] = True
        self.base["complete"] = False
        self.assertEqual(backtest(self.spec, self.rows)["counts"], {"unknown": 1})

    def test_bad_evidence_and_individual_major(self):
        self.a.data["cost_cents"] = True
        self.assertEqual(backtest(self.spec, self.rows)["counts"], {"unknown": 1})
        self.a.data.update(cost_cents=11000000, reputation=True)
        trace = backtest(self.spec, self.rows)["trace"][0]
        self.assertIn("individual", trace["reason"])
        self.assertFalse(trace["requests"])

    def test_uncertainty_or_invented_groups(self):
        for ids in [["a"], ["a","a"], ["a","b","fake"], [], [1]]:
            with self.assertRaises(Unavailable):
                partition({"groups":[{"ids":ids, "cause":"x"}]}, {"a","b"})
        for reply in [{"uncertain":True}, {"groups":[]}, {"major":True}]:
            with Runtime([self.spec], model=lambda q, e: reply) as host:
                for event in self.rows:
                    result = host.ingest(event)
                self.assertEqual(result[0]["status"], "unknown")
                self.assertFalse(host.pending())

    def test_live_http_contract(self):
        received = []
        response = json.dumps(next(iter(self.records.values())))

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices":[{"message":{"content":response}}]}).encode())

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.timeout = 3
            thread = Thread(target=server.handle_request, daemon=True)
            thread.start()
            model = ChatModel(f"http://127.0.0.1:{server.server_port}/chat/completions", "test", timeout=3)
            with Runtime([self.spec], model=model, model_id="test") as host:
                for event in self.rows:
                    host.ingest(event)
                self.assertEqual(len(host.pending()), 1)
            thread.join(4)
        evidence = json.loads(received[0]["messages"][1]["content"])["incidents"]
        self.assertEqual({r["id"] for r in evidence}, {"INC-387", "INC-104", "INC-207"})
        self.assertTrue(all(set(r) == {"id", "note"} for r in evidence))
