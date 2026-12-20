from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from business_sensors import Event, Runtime, sensor
from business_sensors.core.privacy import DataPolicy

RAW = Event("one", "check", "bank", "service", 1, 1, {"text": "PRIVATE-ACCOUNT"})
OTHER = replace(RAW, id="two", type="notice", tenant="other")


@sensor("check", "check")
def inspect_event(event, ctx):
    ctx.investigate("Review", event.data)


class Hardening(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "host.sqlite"

    def test_policy_is_immutable_and_hides_cipher(self):
        from dataclasses import FrozenInstanceError

        policy = DataPolicy(cipher="sensitive")
        self.assertNotIn("sensitive", repr(policy))
        with self.assertRaises(FrozenInstanceError):
            policy.endpoints = ()

    def test_second_writer_during_inference(self):
        with Runtime([], self.path) as peer:
            def model(question, evidence):
                peer.ingest(OTHER)
                return {}

            with Runtime([inspect_event], self.path, model=model) as host:
                self.assertEqual(host.ingest(RAW)[0]["status"], "quiet")
                self.assertEqual(host.db.execute("SELECT count(*) FROM events").fetchone()[0], 2)
                self.assertEqual(host._get("generation", RAW.tenant), 1)

    def test_same_tenant_conflict_is_atomic(self):
        with Runtime([], self.path) as peer:
            def model(question, evidence):
                peer.ingest(replace(OTHER, tenant=RAW.tenant))
                return {}

            with Runtime([inspect_event], self.path, model=model) as host:
                with self.assertRaisesRegex(RuntimeError, "Tenant advanced"):
                    host.ingest(RAW)
                self.assertFalse(host.recordings())
                self.assertEqual(host.ingest(RAW)[0]["status"], "quiet")

    def test_egress_denied_then_minimized(self):
        model = Mock(endpoint="https://approved", return_value={"result": "PRIVATE-REPLY"})
        policy = DataPolicy(record_answers=False, endpoints=(), redact=lambda value: {})
        with Runtime([inspect_event], model=model, policy=policy) as host:
            self.assertEqual(host.ingest(RAW)[0]["status"], "unknown")
            model.assert_not_called()
        allowed = replace(policy, endpoints=(model.endpoint,))
        with Runtime([inspect_event], model=model, policy=allowed) as host:
            self.assertEqual(host.ingest(RAW)[0]["status"], "quiet")
            model.assert_called_once_with("Review", {})
            self.assertFalse(host.recordings())

    def test_protected_round_trip(self):
        try:
            from cryptography.fernet import Fernet, InvalidToken
        except ImportError:
            self.skipTest("Install the privacy extra")
        policy = DataPolicy.protected(Fernet.generate_key())
        with Runtime([inspect_event], self.path, policy=policy) as host:
            result = host.ingest(RAW)
        self.assertNotIn(b"PRIVATE-ACCOUNT", self.path.read_bytes())
        with Runtime([inspect_event], self.path, policy=policy) as reopened:
            self.assertEqual(reopened.pending_reviews(), result)
            self.assertEqual(reopened.ingest(RAW), [])
        self.assertFalse(policy.record_answers)
        with self.assertRaises(InvalidToken):
            Runtime([], self.path, policy=DataPolicy.protected(Fernet.generate_key()))
        with self.assertRaises(ValueError):
            Runtime([], self.path)

    def legacy_database(self):
        with Runtime([], self.path) as host:
            host.ingest(RAW)
            host.db.execute("DELETE FROM kv WHERE bucket='storage'")
            host.db.commit()

    def test_legacy_workspace_stays_readable_without_crypto(self):
        self.legacy_database()
        with Runtime([], self.path) as reopened:
            self.assertEqual(reopened.ingest(RAW), [])
            self.assertEqual(reopened._get("clock", RAW.tenant), RAW.available)

    def test_protection_rejects_plaintext_database(self):
        self.legacy_database()
        with self.assertRaisesRegex(ValueError, "fresh database"):
            Runtime([], self.path, policy=DataPolicy(cipher=Mock()))


class ClientCounts(TestCase):
    def test_exact_overlap_across_threshold(self):
        from packs.dora.recurring_incidents.sensor import distinct_clients

        mask = (1 << 100_000) - 1
        first = dict(client_bitmap=format(mask, "x"), client_index="bank-v1")
        second = dict(first, client_bitmap=format(mask << 1, "x"))
        self.assertEqual(distinct_clients([first, first]), 100_000)
        self.assertEqual(distinct_clients([first, second]), 100_001)

    def test_ambiguous_populations_abstain(self):
        from business_sensors import Unavailable
        from packs.dora.recurring_incidents.sensor import BITMAP_DIGITS, distinct_clients

        first = dict(client_bitmap="a", client_index="bank-v1")
        for patch in (dict(client_index="bank-v2"), dict(clients=[]), dict(client_bitmap=-1),
                      dict(client_bitmap="zz"), dict(client_bitmap="0" * (BITMAP_DIGITS + 1))):
            with self.assertRaises(Unavailable):
                distinct_clients([first, dict(first, **patch)])
        with self.assertRaises(Unavailable):
            distinct_clients([dict(client_bitmap="1")])
        self.assertEqual(distinct_clients([dict(first, client_bitmap="0" * BITMAP_DIGITS)]), 0)

    def test_bitmap_drill_preserves_original_totals(self):
        import json
        from business_sensors import backtest, load_sensor

        pack = Path("packs/dora/recurring_incidents")
        rows = [Event(**json.loads(line)) for line in (pack / "fixtures/events.jsonl").read_text().splitlines()]
        for row in rows[:-1]:
            ids = row.data.pop("clients")
            bits = sum(1 << int(client[1:]) for client in set(ids))
            row.data.update(client_bitmap=format(bits, "x"), client_index="bank")
        records = json.loads((pack / "fixtures/answers.json").read_text())
        result = backtest(load_sensor(pack / "sensor.yaml"), rows, records=records)
        self.assertEqual(result["findings"][0]["details"]["groups"][0]["totals"]["clients"], 11)
