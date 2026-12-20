"""The sensor can be tested without installing the optional provider."""
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch

from business_sensors import Event, Variant, load_sensor
from business_sensors.connectors.evidence import PostgresClaims
from business_sensors.core.claims import verdict_at
from examples.claims import JUNE, MAY, ROOT, SERVICE, TENANT
from examples.evidence import check, demonstrate

REPORT = Event("draft", "recovery.claim", TENANT, SERVICE, MAY, JUNE,
               dict(attribute="restore_test", value="passed", citation="R2"))


class EvidenceTests(TestCase):
    def setUp(self):
        self.connector = PostgresClaims(TENANT, "secret", Path("test-ledger"))
        self.plan = Variant(load_sensor(ROOT / "sensor.yaml"))
        self.capture = Mock()
        sdk = SimpleNamespace(Claim=SimpleNamespace, Scope=SimpleNamespace,
                              EvidenceLedger=Mock(return_value=SimpleNamespace(capture=self.capture)))
        modules = {"orlog.errors": SimpleNamespace(OrlogError=RuntimeError), "orlog.evidence": sdk,
                   "orlog.postgres": SimpleNamespace(PostgresEvidence=Mock())}
        stub = patch.dict(sys.modules, modules)
        stub.start()
        self.addCleanup(stub.stop)

    def verify(self, status, reason):
        self.capture.return_value = SimpleNamespace(snapshot_id="receipt", decision=SimpleNamespace(
            status=status, reason=reason))
        return self.connector.capture(REPORT)

    def test_report_and_knowledge_cutoffs_stay_distinct(self):
        sealed = self.verify("REJECTED", "UNSUPPORTED")
        claim = self.capture.call_args.args[1]
        self.assertEqual((claim.scope.tenant, claim.scope.entity, claim.citation), (TENANT, SERVICE, "R2"))
        self.assertEqual(claim.as_of, "2026-05-01T00:00:00+00:00")
        self.assertEqual(claim.known_as_of, "2026-06-01T00:00:00+00:00")
        finding, = self.plan.run([sealed])["findings"]
        self.assertFalse(finding["uncertain"])
        self.assertEqual(finding["details"]["snapshot_id"], "receipt")
        self.assertNotIn("secret", repr(self.connector) + str(sealed))

    def test_uncertainty_and_receipt_integrity(self):
        for reason in ("SOURCE_UNAVAILABLE", "INCOMPLETE_HISTORY", "STALE_WATERMARK"):
            event = self.verify("ABSTAINED", reason)
            self.assertEqual(verdict_at(event), "ABSTAINED")
            row, = self.plan.run([event])["findings"]
            self.assertTrue(row["uncertain"])
            self.assertEqual(row["details"]["reason"], reason)
        event.data["evidence"]["snapshot_id"] = "different"
        self.assertEqual(self.plan.run([event])["findings"][0]["details"]["verdict"], "INVALID")

    def test_only_positive_confirmation_is_quiet(self):
        self.assertFalse(self.plan.run([self.verify("VERIFIED", "SUPPORTED")])["findings"])
        for status, reason in (("VERIFIED", "EXPIRED"), ("REJECTED", "SUPPORTED"), ("OTHER", "SUPPORTED")):
            self.assertEqual(verdict_at(self.verify(status, reason)), "INVALID")
        self.assertEqual(verdict_at(self.verify("REJECTED", "NOT_FOUND")), "NOT_FOUND")

    def test_scope_and_storage_failures(self):
        for event in (replace(REPORT, tenant="elsewhere"), replace(REPORT, data={})):
            self.assertEqual(verdict_at(self.connector.capture(event)), "INVALID")
        padded = replace(REPORT, entity=" service:payments")
        self.assertEqual(verdict_at(self.connector.capture(padded)), "INVALID")
        self.capture.assert_not_called()
        for error in (PermissionError, RuntimeError):
            self.capture.side_effect = error("secret")
            self.assertEqual(self.connector.capture(REPORT).data["evidence"], {"verdict": "UNAVAILABLE"})
        with patch.dict(sys.modules, {"orlog.evidence": None}):
            self.assertEqual(verdict_at(self.connector.capture(REPORT)), "UNAVAILABLE")

    def test_demo_rejects_an_unexpected_verdict(self):
        self.verify("REJECTED", "EXPIRED")
        with self.assertRaises(RuntimeError) as error:
            check(Mock(ingest=Mock(return_value=[dict(status="open")])), self.connector, "original", "UNSUPPORTED")
        self.assertIn("Unexpected", str(error.exception))

    def test_tenant_binding_is_immutable(self):
        with self.assertRaises(FrozenInstanceError) as failure:
            self.connector.tenant = "different"
        self.assertIn("tenant", str(failure.exception))

    def test_demo_publishes_drill_before_any_reads_and_flushes_receipts(self):
        db = MagicMock()
        output = Mock()
        observations = []
        answers = iter([("ABSTAINED", "INCOMPLETE_HISTORY"), ("REJECTED", "UNSUPPORTED"),
                        ("VERIFIED", "SUPPORTED"), ("ABSTAINED", "SOURCE_UNAVAILABLE")])

        def capture(provider, claim):
            observations.append(output.flush.call_count)
            status, reason = next(answers)
            return SimpleNamespace(snapshot_id=reason, decision=SimpleNamespace(status=status, reason=reason))

        self.capture.side_effect = capture
        with patch.dict(sys.modules, {"psycopg": db}), patch("sys.stdout", output):
            receipt = demonstrate("reader", "writer", Path("test-ledger"))
        db.connect.assert_called_once_with("writer", autocommit=True)
        self.assertEqual(receipt, "UNSUPPORTED")
        self.assertEqual(observations, [1, 2, 4, 5])
        self.assertEqual(output.flush.call_count, 6)
