"""A failed drill must remain actionable even if the report cannot be checked."""
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from datetime import datetime, timezone
from importlib.util import find_spec
from io import StringIO
import json
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from business_sensors import Event, Unavailable, Variant, load_sensor
from business_sensors.connectors.claims import OrlogClaims
from business_sensors.core.claims import capture_claim, verdict_at
from business_sensors.core.temporal import seal
from examples.claims import ROOT, DRILLS, JUNE, TENANT, SERVICE, reports, run
from examples.claims.__main__ import connected, disconnected

IDS = {name: name for name in DRILLS}
RAW = next(reports(IDS))
VERDICTS = dict(stale="EXPIRED", **{"wrong-service": "UNSUPPORTED"},
                contradiction="UNSUPPORTED", accurate="VERIFIED")


class Recorded:
    def verify(self, event):
        return VERDICTS[event.id]


class Claims(TestCase):
    def setUp(self):
        self.plan = Variant(load_sensor(ROOT / "sensor.yaml"))

    @patch.dict("os.environ", BUSINESS_SENSORS_HMAC_KEY="01" * 32)
    def test_recorded_and_live_have_same_contract(self):
        captured = [capture_claim(e, Recorded()) for e in reports(IDS)]
        rows = [json.loads(line) for line in (ROOT / "fixtures/events.jsonl").read_text().splitlines()]
        self.assertEqual(rows, [asdict(e) for e in captured])
        result = self.plan.run([Event(**r) for r in rows])
        self.assertEqual(result["counts"], dict(open=1, remind=2, quiet=1))
        self.assertEqual(result["workload"]["detection_reviews"], 3)
        self.assertEqual(result["requests"], 0)
        self.assertEqual([r["details"]["citation"] for r in result["findings"]], ["R1", "R3", "R2"])

    def test_outage_and_missing_dependency_preserve_drill_alert(self):
        for verifier in (None, OrlogClaims(TENANT, disconnected),
                         Mock(verify=Mock(side_effect=ImportError("private"))),
                         Mock(verify=Mock(side_effect=TimeoutError("secret")))):
            with redirect_stdout(StringIO()) as out:
                alerts = run(verifier, IDS)
            self.assertIn("uncertain review", out.getvalue())
            self.assertEqual([a["event"] for a in alerts if not a["uncertain"]], ["R2"])
            self.assertEqual([a["details"]["verdict"] for a in alerts[1:]], ["UNAVAILABLE"]*4)
            self.assertNotIn("secret", str(alerts))

    def test_verified_failure_is_quiet_only_for_the_report(self):
        with redirect_stdout(StringIO()):
            found = run(Recorded(), IDS)
        self.assertEqual([row["event"] for row in found], ["R2", "stale", "wrong-service", "contradiction"])
        self.assertFalse(any(row["uncertain"] for row in found))

    def test_unavailable_never_scores(self):
        for result in ("NOT_FOUND", "UNAVAILABLE", "INVALID", "yes", None):
            snap = capture_claim(RAW, Mock(verify=Mock(return_value=result)))
            score = self.plan.run([snap], {(TENANT, SERVICE): True})
            self.assertEqual(score["coverage"]["recall"], 0)
            self.assertEqual(score["workload"]["uncertain_reviews"], 1)
        self.assertEqual(verdict_at(snap), "INVALID")

    def test_wrong_shape_and_wrong_scope(self):
        snap = capture_claim(RAW, Recorded())
        with self.assertRaises(Unavailable):
            verdict_at(seal(RAW, dict(verdict="unknown"), key=bytes.fromhex("01" * 32)))
        for event in (RAW, replace(snap, entity="cards"), replace(snap, tenant="elsewhere"),
                      replace(snap, available=JUNE+1), replace(snap, id="different")):
            self.assertTrue(self.plan.run([event])["findings"][0]["uncertain"])
        for update in (dict(attribute="other"), dict(value="not passed"), dict(citation="")):
            wrong = replace(RAW, data=dict(RAW.data, **update))
            verified = capture_claim(wrong, Mock(verify=Mock(return_value="VERIFIED")))
            self.assertTrue(self.plan.run([verified])["findings"][0]["uncertain"])

    def test_availability_inclusive_and_tenant_bound(self):
        events = [SimpleNamespace(recorded_at=datetime.fromtimestamp(t, timezone.utc)) for t in (JUNE, JUNE+1)]
        read = Mock(return_value=events)
        provider = OrlogClaims(TENANT, read)
        with self.assertRaises(Unavailable):
            provider.visible(replace(RAW, tenant="another"))
        read.assert_not_called()
        self.assertEqual(provider.visible(RAW), events[:1])

    @skipUnless(find_spec("orlog"), "optional Orlog integration")
    def test_heimdall_real_log(self):
        with redirect_stdout(StringIO()):
            rows = connected()
        self.assertEqual([r["event"] for r in rows], ["R2", "stale", "wrong-service", "contradiction"])
        self.assertEqual([r["details"]["verdict"] for r in rows[1:]], ["EXPIRED", "UNSUPPORTED", "UNSUPPORTED"])

    def test_operator_sees_failure_before_verification_starts(self):
        stream = Mock(wraps=StringIO())

        observations = []

        def verify(event):
            observations.append((stream.flush.called, stream.getvalue()))
            return VERDICTS[event.id]

        with redirect_stdout(stream):
            run(Mock(verify=verify), IDS)
        self.assertEqual(len(observations), len(VERDICTS))
        self.assertEqual(observations[0], (True, "Independent drill alerts: ['R2']\n"))
