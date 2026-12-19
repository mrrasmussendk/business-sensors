import json
import runpy
import sys
from dataclasses import replace
from io import BytesIO, StringIO
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from business_sensors import Event, Runtime, Unavailable, backtest, load_sensor
from business_sensors_openlore import LIMIT, OpenLore
from business_sensors_dora.forgotten_lessons import demo
from business_sensors_dora.forgotten_lessons.sensor import capture

ROOT = Path(__file__).resolve().parents[1] / "packs/dora/forgotten_lessons"
PATH = "/lessons/replay.json"
LOCAL = "http://127.0.0.1:8080"
LESSON = json.loads((ROOT / "knowledge/lessons/replay.json").read_text())


def serve(raw):
    opener = Mock()
    opener.open.return_value = BytesIO(raw)
    return patch("urllib.request.build_opener", return_value=opener)


def envelope(**changes):
    body = dict(stdout=json.dumps(LESSON), exit_code=0, is_error=False)
    return json.dumps({**body, **changes}).encode()


class Knowledge(unittest.TestCase):
    def test_operator_binding(self):
        reader = OpenLore("https://lore.example/", PATH, "restricted")
        self.assertEqual(reader.req.full_url, "https://lore.example/api/shell")
        self.assertEqual(reader.req.get_header("Authorization"), "Bearer restricted")
        self.assertEqual(json.loads(reader.req.data), {"command": "cat /lessons/replay.json"})
        self.assertFalse(OpenLore(LOCAL, PATH).req.has_header("Authorization"))

    def test_no_remote_plaintext_or_commands(self):
        for origin in ("http://lore.example", "ftp://localhost", "https://", "https://u@host",
                       LOCAL + "/foo", LOCAL + "?token=a", LOCAL + "#part"):
            with self.assertRaises(ValueError):
                OpenLore(origin, PATH)
        for path in ("/../private.json", "/a;ls.json", "relative.json"):
            with self.assertRaises(ValueError):
                OpenLore(LOCAL, path)

    def test_response_bound(self):
        raw = envelope().ljust(LIMIT)
        with serve(raw):
            self.assertEqual(OpenLore(LOCAL, PATH).read(), LESSON)
        with serve(raw + b" "), self.assertRaises(Unavailable):
            OpenLore(LOCAL, PATH).read()

    def test_denial_and_malformed_replies(self):
        for raw in (envelope(exit_code=1), envelope(is_error=True), envelope(stdout=1),
                    envelope(exit_code=False), envelope(stdout="[]"), b"{}", b"[]", b"bad"):
            with serve(raw), self.assertRaises(Unavailable):
                OpenLore(LOCAL, PATH).read()


class Lessons(unittest.TestCase):
    def setUp(self):
        self.spec = load_sensor(ROOT / "sensor.yaml")
        self.events = list(demo.proposals(""))
        self.event = self.events[0]
        self.records = json.loads((ROOT / "fixtures/answers.json").read_text())

    def test_replay(self):
        report = backtest(self.spec, self.events, records=self.records)
        self.assertEqual(report["counts"], {"open": 1, "quiet": 1, "remind": 1})
        gap, unclear = report["findings"]
        self.assertEqual((gap["severity"], unclear["severity"]), (2, 1))
        self.assertEqual(gap["details"]["lesson_quote"], LESSON["text"])
        self.assertEqual(unclear["details"]["decision"], "uncertain")

    def test_demo_reads_openlore(self):
        with patch.dict("os.environ", OPENLORE_ORIGIN=LOCAL), patch("sys.stdout", new_callable=StringIO) as log:
            with patch("urllib.request.build_opener") as build:
                build.return_value.open.side_effect = lambda *a, **kw: BytesIO(envelope())
                demo.main()
            self.assertEqual(build.call_count, 3)
            self.assertIn("PIR-27", log.getvalue())
            self.assertIn(LOCAL, log.getvalue())

    def test_module_entrypoint_offline(self):
        with patch.dict("os.environ", OPENLORE_ORIGIN=""), patch("sys.stdout", new_callable=StringIO) as log:
            with patch.dict(sys.modules):
                sys.modules.pop(demo.__name__)
                module = runpy.run_module(demo.__name__, run_name="__main__")
            self.assertIn("frozen snapshots", log.getvalue())
            self.assertEqual(list(module["proposals"]("")), self.events)

    def test_demo_rejects_missing_memory(self):
        with serve(b"{}"), patch.dict("os.environ", OPENLORE_ORIGIN=LOCAL), patch("sys.stdout", StringIO()):
            with self.assertRaises(SystemExit):
                demo.main()

    def test_provider_failure_strips_injected_snapshot(self):
        reader = Mock()
        reader.read.side_effect = Unavailable("offline")
        event = capture(self.event, reader, "PIR-27")
        self.assertEqual(set(event.data), {"procedure"})
        self.assert_review(event)

    def assert_review(self, event):
        with Runtime([self.spec], records=self.records) as host:
            finding, = host.ingest(event)
            self.assertEqual(finding["details"]["decision"], "uncertain")
            self.assertFalse(finding["requests"])

    def test_scope_and_expiry(self):
        now = self.event.available
        for changes in (dict(tenant="other"), dict(service="other"), dict(status="draft"),
                        dict(id="other"), dict(published=now+1), dict(expires=now),
                        dict(published=-1), dict(published=True), dict(expires="later"),
                        dict(text=" "), dict(extra="private")):
            reader = Mock()
            reader.read.return_value = dict(LESSON, **changes)
            rejected = capture(self.event, reader, "PIR-27")
            self.assertNotIn("lesson", rejected.data)
            self.assert_review(rejected)

    def test_publication_boundaries(self):
        reader = Mock()
        reader.read.return_value = dict(LESSON, published=self.event.available, expires=self.event.available+1)
        event = capture(self.event, reader, "PIR-27")
        self.assertIn("lesson", event.data)
        reader.read.return_value["text"] = "changed"
        self.assertEqual(event.data["lesson"]["text"], LESSON["text"])
        reader.read.return_value["published"] = 0
        self.assertIn("lesson", capture(event, reader, "PIR-27").data)

    def test_tampering(self):
        self.assert_review(replace(self.event, data=dict(self.event.data, fingerprint="changed")))
        self.assert_review(replace(self.event, tenant="other"))

    def test_fabricated_consistency_cannot_silence_a_review(self):
        good = dict(decision="consistent", lesson_quote=LESSON["text"], procedure_quote=self.event.data["procedure"])
        for bad in (dict(lesson_quote="fiction"), dict(procedure_quote=" "), dict(decision="ok")):
            with Runtime([self.spec], model=Mock(return_value=dict(good, **bad))) as host:
                finding, = host.ingest(self.event)
                self.assertEqual(finding["severity"], 1)
                self.assertIn("reason", finding["details"])

    def test_missing_record(self):
        with Runtime([self.spec]) as host:
            finding, = host.ingest(self.event)
            self.assertEqual(finding["details"]["lesson_id"], "PIR-27")
            self.assertEqual(finding["details"]["decision"], "uncertain")
            self.assertEqual(host.ingest(self.event), [])
