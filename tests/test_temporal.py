"""Two clocks, one decision record, no knowledge reads in replay."""
from contextlib import redirect_stdout
from dataclasses import asdict, replace
from io import StringIO
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from business_sensors import Variant, Unavailable, load_sensor
from business_sensors.core import digest
from business_sensors.core.temporal import Fact, FixtureFacts, capture, evidence_at
from business_sensors.connectors.orlog import OrlogFacts, iso, seconds
from examples.temporal.__main__ import APRIL, MAY, JUNE, ROOT, ORIGINAL, CORRECTED, demonstrate

ATTR = "classification"
KEY = ORIGINAL.tenant, ORIGINAL.entity, ATTR
EARLY = Fact("standard", "assessment-april", APRIL, APRIL)
LATE = Fact("critical_or_important", "correction-june", APRIL, JUNE)
SOURCE = FixtureFacts({KEY: [LATE, EARLY]})
QUERY = "supplier:pdf.classification"
CITE = dict(event_id="source", valid_from=iso(APRIL), valid_to=None, recorded_at=iso(MAY))
ANSWER = dict(verified=True, abstained=False, claim=QUERY+" = standard",
              as_of=iso(APRIL), citations=[CITE])


class Temporal(TestCase):
    def setUp(self):
        key = patch.dict("os.environ", BUSINESS_SENSORS_HMAC_KEY="01" * 32)
        key.start()
        self.addCleanup(key.stop)
        self.plan = Variant(load_sensor(ROOT / "sensor.yaml"))
        self.may = capture(ORIGINAL, ATTR, SOURCE)
        self.june = capture(CORRECTED, ATTR, SOURCE)

    def test_frozen_demo_matches_fixture(self):
        rows = [json.loads(row) for row in (ROOT / "fixtures/events.jsonl").read_text().splitlines()]
        self.assertEqual(rows, [asdict(self.may), asdict(self.june)])
        with redirect_stdout(StringIO()) as out:
            demonstrate([self.may, self.june])
        self.assertIn("PASS", out.getvalue())
        old = self.plan.run([self.june, self.may], cutoff=MAY)
        self.assertEqual(old["requests"], 0)
        self.assertEqual(old["findings"][0]["details"]["citation"], EARLY.citation)
        self.assertEqual(evidence_at(self.june, ATTR), LATE)
        self.assertEqual(self.june.data["source"]["previous"], ORIGINAL.id)

    def test_demo_requires_both_cutoffs_and_a_detection(self):
        with redirect_stdout(StringIO()):
            for events in ([self.may], [self.june], [ORIGINAL, self.june]):
                with self.assertRaises(RuntimeError):
                    demonstrate(events)

    def test_scope_and_order(self):
        for event in (replace(ORIGINAL, tenant="other"), replace(ORIGINAL, entity="abc")):
            with self.assertRaises(Unavailable):
                SOURCE.read(event, ATTR)
        with self.assertRaises(Unavailable):
            FixtureFacts({KEY: [EARLY, EARLY]}).read(ORIGINAL, ATTR)
        with self.assertRaises(AttributeError):
            EARLY.value = "anything"
        self.assertTrue(replace(EARLY, valid_from=0).visible(ORIGINAL))
        for edit in (dict(valid_from=MAY), dict(valid_to=APRIL), dict(recorded_at=MAY+0.001)):
            self.assertFalse(replace(EARLY, **edit).visible(ORIGINAL))
        for invalid in (-1, float("nan"), True, "unknown"):
            with self.assertRaises(ValueError):
                replace(EARLY, recorded_at=invalid).visible(ORIGINAL)

    def test_uncertainty_never_scores(self):
        wrong = replace(ORIGINAL, data={"classification": "unknown"})
        rows = [ORIGINAL, replace(self.may, tenant="other"), capture(ORIGINAL, "other", SOURCE),
                capture(wrong, ATTR, SOURCE), capture(ORIGINAL, ATTR, FixtureFacts({})),
                capture(ORIGINAL, ATTR, FixtureFacts({KEY: [replace(EARLY, value="unknown")]}))]
        for event in rows:
            result = self.plan.run([event], {(event.tenant, event.entity): True})
            self.assertEqual(result["coverage"]["recall"], 0)
            self.assertEqual(result["workload"]["uncertain_reviews"], 1)

    def test_recheck_even_if_fingerprint_matches(self):
        evidence = dict(attribute=ATTR, fact=asdict(LATE))
        data = dict(self.may.data, evidence=evidence, fingerprint=digest([asdict(ORIGINAL), evidence]))
        with self.assertRaises(Unavailable):
            evidence_at(replace(self.may, data=data), ATTR)
        for value in (None, LATE):
            event = capture(ORIGINAL, ATTR, Mock(read=Mock(return_value=value)))
            self.assertIn("abstention", event.data["evidence"])

    def test_capture_is_detached_and_error_messages_are_redacted(self):
        raw = replace(ORIGINAL, data=dict(ORIGINAL.data))
        event = capture(raw, ATTR, SOURCE)
        raw.data.clear()
        self.assertEqual(evidence_at(event, ATTR), EARLY)
        broken = Mock(read=Mock(side_effect=OSError("private path")))
        self.assertNotIn("private path", str(capture(raw, ATTR, broken).data))


class Adapter(TestCase):
    def test_exact_key_both_clocks(self):
        recall = Mock(return_value=ANSWER)
        adapter = OrlogFacts(ORIGINAL.tenant, recall)
        snap = capture(ORIGINAL, ATTR, adapter)
        recall.assert_called_once_with(QUERY, as_of=iso(APRIL), known_as_of=iso(MAY))
        self.assertEqual(evidence_at(snap, ATTR), Fact("standard", "source", APRIL, MAY))
        self.assertEqual(seconds("2026-05-01T00:00:00.500Z"), MAY+0.5)
        with self.assertRaises(Unavailable):
            seconds("2026-05-01T00:00:00")

    def test_no_fuzzy_or_cross_workspace_lookup(self):
        call = Mock()
        adapter = OrlogFacts(ORIGINAL.tenant, call)
        for event, attribute in ((replace(ORIGINAL, tenant="other"), ATTR),
                                 (ORIGINAL, "x.y"), (replace(ORIGINAL, entity="supplier "), ATTR)):
            with self.assertRaises(Unavailable):
                adapter.read(event, attribute)
        call.assert_not_called()

    def test_malformed_abstaining_or_late_answers(self):
        for change in (dict(verified=False), dict(abstained=True), dict(claim="other = standard"),
                       dict(as_of=iso(MAY)), dict(citations=[]), dict(citations=[CITE, CITE]),
                       dict(citations=[dict(CITE, valid_to=iso(APRIL))]),
                       dict(citations=[dict(CITE, recorded_at=iso(JUNE))])):
            adapter = OrlogFacts(ORIGINAL.tenant, Mock(return_value=dict(ANSWER, **change)))
            event = capture(ORIGINAL, ATTR, adapter)
            self.assertIn("abstention", event.data["evidence"])
