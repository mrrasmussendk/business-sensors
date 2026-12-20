import json
from dataclasses import replace
from pathlib import Path
import unittest

from business_sensors import Event, Runtime, Unavailable, load_sensor
from business_sensors.core import digest
from business_sensors_dora.discovery.index import LessonIndex, MAX_OPEN, Selection
from business_sensors_dora.discovery.catalog import MAX_DOCUMENTS

PACK = Path(__file__).resolve().parents[1] / "packs/dora/discovery"
RAW = Event(**json.loads((PACK / "fixtures/changes.jsonl").read_text().splitlines()[0]))
APPROVAL = replace(RAW, type="lesson.approved", id="approval", available=RAW.available+1,
                   data=dict(lesson_id="INC-2045", version="1"))


def concepts(text):
    return ["duplicate"] if "timeout" in text or "acknowledgement" in text else []


class Reassessment(unittest.TestCase):
    def setUp(self):
        self.spec = load_sensor(PACK / "sensor.yaml")
        self.source = json.loads((PACK / "knowledge/catalog.json").read_text())
        self.rows = self.source["incident-reviews"]
        self.old = self.spec.capture(RAW, Selection(self.source))

    def test_sparse_cross_team_match(self):
        self.rows.extend(dict(self.rows[1], id=str(n)) for n in range(5000))
        index = LessonIndex(self.spec, self.source, APPROVAL, concepts)
        matches = index.search(replace(RAW, available=APPROVAL.available)).catalog
        self.assertEqual(sum(map(len, matches.values())), MAX_DOCUMENTS)
        self.assertEqual(matches["incident-reviews"][0]["id"], "INC-2045")
        only_link = replace(APPROVAL, entity="new", data=dict(procedure="other", dependencies=["ledger"]))
        self.assertEqual(index.search(only_link).catalog["recovery-procedures"][0]["id"], "OPS-18")

    def test_new_lesson_reopens_once(self):
        self.rows[0]["version"] = "2"
        approval = replace(APPROVAL, data=dict(APPROVAL.data, version="2"))
        index = LessonIndex(self.spec, self.source, approval, concepts)
        change, = index.reassess([self.old, self.old])
        self.assertEqual(change.available, approval.available)
        self.assertNotEqual(change.id, self.old.id)
        self.assertEqual(change.data["lineage"]["previous"], self.old.id)
        self.assertEqual(self.old.data["catalog"]["incident-reviews"][1]["version"], "1")
        self.assertEqual(index.reassess([change]), [])
        self.assertEqual(index.reassess([self.old]), [change])
        with Runtime([self.spec], model=self.judge) as host:
            row, = host.ingest(change)
            self.assertEqual(row["details"]["lineage"]["approval"], approval.id)
            self.assertFalse(row["uncertain"])
            self.assertEqual(host.ingest(change), [])

    @staticmethod
    def judge(question, evidence):
        if "candidates" in evidence:
            return dict(ids=["INC-2045"])
        return dict(decision="gap", lesson_quote="loan payout", procedure_quote="timeout")

    def test_no_matches_and_wrong_scope(self):
        index = LessonIndex(self.spec, self.source, APPROVAL)
        self.assertEqual(index.reassess([self.old, RAW]), [])
        for bad in (RAW, replace(APPROVAL, tenant="other"), replace(APPROVAL, data=dict(dependencies="x"))):
            with self.assertRaises(Unavailable):
                index.search(bad)
        self.assertEqual(index.reassess([replace(self.old, tenant="other"),
                                          replace(self.old, available=APPROVAL.available+1)]), [])

    def test_approval_and_budget(self):
        index = LessonIndex(self.spec, self.source, APPROVAL, concepts)
        self.assertEqual(len(index.reassess([RAW]*MAX_OPEN)), 1)
        with self.assertRaises(ValueError):
            index.reassess([self.old]*(MAX_OPEN+1))
        with self.assertRaises(ValueError):
            LessonIndex(self.spec, self.source, RAW).reassess([])
        for change in (dict(lesson_id="unpublished"), dict(version="3")):
            invalid = replace(APPROVAL, data=dict(APPROVAL.data, **change))
            with self.assertRaises(Unavailable):
                LessonIndex(self.spec, self.source, invalid).reassess([])

    def test_reject_ambiguous_and_missing(self):
        self.rows.append(self.rows[0])
        with self.assertRaises(Unavailable):
            LessonIndex(self.spec, self.source, APPROVAL)
        with self.assertRaises(Unavailable):
            LessonIndex(self.spec, {}, APPROVAL)

    def test_lineage_requires_exact_link(self):
        for lineage in ([], {}, dict(previous="p", approval="a", lesson_id="id")):
            event_id = digest([RAW.tenant, lineage]) if lineage == {} else RAW.id
            bad = replace(RAW, id=event_id, data=dict(RAW.data, lineage=lineage))
            frozen = self.spec.capture(bad, Selection(self.source))
            self.assertNotIn("catalog", frozen.data)

    def test_frozen_selection_and_scope(self):
        indexed = LessonIndex(self.spec, self.source, APPROVAL, concepts)
        query = replace(RAW, available=APPROVAL.available)
        prioritized = indexed.search(query, "INC-1772")
        self.assertEqual(prioritized.catalog["incident-reviews"][0]["id"], "INC-1772")
        selected = indexed.search(query)
        with self.assertRaises(AttributeError):
            selected.catalog = {}
        self.assertEqual(selected.read()["incident-reviews"][0]["id"], "INC-2045")
        self.assertEqual(indexed.reassess([replace(RAW, tenant="other")]), [])
        self.assertEqual(indexed.reassess([replace(RAW, available=APPROVAL.available+1)]), [])
        changed, = indexed.reassess([query])
        self.assertEqual(changed.data["lineage"]["approval"], APPROVAL.id)
        with Runtime([self.spec]) as host:
            row, = host.ingest(changed)
            self.assertTrue(row["uncertain"])
            self.assertEqual(row["details"]["lineage"]["previous"], query.id)
