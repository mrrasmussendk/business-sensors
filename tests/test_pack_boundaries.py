"""Contract boundaries for the installed sensor pack APIs."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

try:
    import yaml
except ImportError:
    raise unittest.SkipTest("Install the yaml extra")
from business_sensors import Unavailable
from business_sensors.cli.projects import read_events
from packs.dora.customer_impact.demo import events, run
from packs.dora.recurring_incidents import sensor as incidents
from packs.dora.recovery_testing import sensor as drills
from packs.dora.supplier_drift import sensor as supplier
from packs.dora.supplier_drift import supplier_signals as signals

PACK = Path(__file__).resolve().parents[1] / "packs/dora"


def settings(case):
    return yaml.safe_load((PACK / case / "sensor.yaml").read_text())


class IncidentBoundaries(unittest.TestCase):
    def setUp(self):
        rows = list(read_events(PACK / "recurring_incidents/fixtures/events.jsonl"))
        self.sample, self.review = rows[1], rows[-1]
        self.policy = settings("recurring_incidents")
        self.base = self.review.data

    def category(self, **fields):
        row = replace(self.sample, data=dict(self.sample.data, clients=[], **fields))
        result = incidents.evaluate([row], self.base, self.policy["thresholds"])
        return result["categories"]["9(1)"]

    def test_population_thresholds(self):
        self.assertTrue(self.category(relevant_party=True))
        self.assertFalse(self.category(counterparts=list("abc")))
        self.assertTrue(self.category(counterparts=list("abcd")))
        with self.assertRaises(Unavailable):
            self.category(counterparts=list(range(11)))
        self.base["clients"] = 2_000_000
        for n in (100_000, 100_001):
            self.sample.data["clients"] = list(range(n))
            assessment = incidents.evaluate([self.sample], self.base, self.policy["thresholds"])
            self.assertEqual(assessment["categories"]["9(1)"], n > 100_000)

    def test_transaction_count_and_value_are_independent(self):
        for count, value, expected in ((100, 0, False), (101, 0, True), (1, 1000000, False),
                                       (1, 1000001, True), (1, 2, False)):
            self.assertEqual(self.category(transactions=dict.fromkeys(range(count), value)), expected)

    def test_malformed_incident_evidence(self):
        for invalid in [dict(note=" "), dict(note="z"*2001), dict(transactions={"t": -1}),
                        dict(transactions=[]), dict(clients=[""]), dict(states=["XX"]),
                        dict(cost_cents=False), dict(duration=1799), dict(clients="ABC")]:
            with self.subTest(invalid=list(invalid)), self.assertRaises(Unavailable):
                incidents.validate(replace(self.sample, data={**self.sample.data, **invalid}))
        self.sample.data.update(duration=1800, note="z"*2000, transactions={"t": 0})
        incidents.validate(self.sample)
        self.assertTrue(incidents.number(0))

    def test_invalid_groupings(self):
        group = {"ids": ["A"], "cause": "x"*500}
        self.assertEqual(incidents.partition({"groups": [group]}, ["A"]), [group])
        for bad in (dict(cause=""), dict(cause="c"*501), dict(ids="A"), dict(ids=[]), dict(extra=True)):
            with self.assertRaises(Unavailable):
                incidents.partition({"groups": [{**group, **bad}]}, ["A"])
        for bad in ({"groups": {}}, {"groups": [], "extra": 1}, {"groups": [None]}):
            with self.assertRaises(Unavailable):
                incidents.partition(bad, [])

    def test_exact_time_and_capacity_boundaries(self):
        self.policy["input"]["max_incidents"] = 2
        spec = incidents.compile_sensor(self.policy)
        now = self.review.available
        first = replace(self.sample, occurred=incidents.cutoff(now, 6))
        second = replace(self.sample, id="B", occurred=now-3600, available=now)
        ctx = Mock(now=now)
        ctx.history.return_value = [first, second]
        ctx.investigate.return_value = {"groups": [{"ids": [first.id, "B"], "cause": "router"}]}
        spec.observe(self.review, ctx)
        ctx.history.assert_called_once_with("incident.assessed", days=186, limit=3)
        ctx.investigate.assert_called_once()
        ctx.history.return_value.append(replace(second, id="C"))
        with self.assertRaisesRegex(Unavailable, "limit"):
            spec.observe(self.review, ctx)
        self.base.update(clients=0)
        with self.assertRaisesRegex(Unavailable, "baselines"):
            spec.observe(self.review, ctx)


class SupplierBoundaries(unittest.TestCase):
    def setUp(self):
        self.policy = settings("supplier_drift")["signals"]
        self.row = next(read_events(PACK / "supplier_drift/fixtures/events.jsonl"))

    def test_snapshot_constraints(self):
        functions = self.row.data["functions"]
        self.assertEqual(supplier.snapshot(self.row, len(functions))["revision"], 1)
        for change in (dict(revision=0), dict(functions={}), dict(functions=[None]),
                       dict(functions=[dict(functions[0], id=" ")]), dict(complete=False)):
            with self.assertRaises(Unavailable):
                supplier.snapshot(replace(self.row, data={**self.row.data, **change}), 10)
        with self.assertRaises(Unavailable):
            supplier.snapshot(self.row, 0)
        self.assertTrue(supplier.text("ABC", 3))
        self.assertFalse(supplier.text("ABCD", 3))

    def test_review_integrity(self):
        ctx = Mock()
        item = {"id": "A", "impact": "routine", "reason": "available"}
        for change in (dict(id="B"), dict(reason=""), dict(impact="major"), dict(extra=True)):
            ctx.investigate.return_value = {"reviews": [{**item, **change}]}
            self.assertEqual(supplier.analyze(ctx, {"question":"q"}, {}, ["A"])[1], "unavailable")
        for reply in ({"reviews":[item], "extra": 1}, {"reviews":{}}, {"reviews":[None]}):
            ctx.investigate.return_value = reply
            self.assertEqual(supplier.analyze(ctx, {"question":"q"}, {}, ["A"])[0], {})

    def test_usage_must_meet_both_thresholds(self):
        for before, after, hit in ((2,5,True), (0,4,False), (4,6,False)):
            row = replace(self.row, type=self.policy["usage"], data=dict(
                workflow="A", previous_users=before, current_users=after, net_new=after-before))
            self.assertEqual(signals.normalize(row,self.policy)[-1],hit)

    def test_signal_limits(self):
        count = dict(workflow="a", metric="departments", before=0, after=1)
        for change in (dict(before=True),dict(after=-1),dict(workflow="a"*81),
                       dict(metric="fallback_available",before=1,after=False),dict(workflow=" ")):
            with self.assertRaises(Unavailable):
                signals.normalize(replace(self.row, data={**count, **change}), self.policy)
        row = replace(self.row, data=count)
        self.assertTrue(signals.normalize(row, self.policy)[-1])
        ctx = SimpleNamespace(now=row.occurred + self.policy["days"] * 86400, memory={})
        self.assertIsNotNone(signals.remember(row, ctx, self.policy, 1))
        self.assertIsNone(signals.remember(row, ctx, self.policy, 1))
        for change in (dict(workflow="new"),dict(after=2)):
            with self.assertRaises(Unavailable):
                signals.remember(replace(row, data={**count, **change}), ctx, self.policy, 1)


class ExerciseBoundaries(unittest.TestCase):
    def setUp(self):
        self.refs = dict(P="one", R="two", L="three")
        self.review = SimpleNamespace(data={"documents": self.refs}, occurred=1)
        self.config = dict(max_documents=3, history_days=1, document="doc")
        self.ctx = Mock()
        self.ctx.history.return_value = [
            SimpleNamespace(id=key, data=dict(ref=ref, title="t"*100, text="x"*2500), occurred=1)
            for ref, key in self.refs.items()]

    def test_record_limits(self):
        self.assertEqual(len(drills._records(self.review, self.ctx, self.config)), 3)
        self.ctx.history.assert_called_once_with("doc", days=1, limit=4)
        self.ctx.history.return_value.append(self.ctx.history.return_value[0])
        with self.assertRaisesRegex(Unavailable, "Too many"):
            drills._records(self.review, self.ctx, self.config)

    def test_document_integrity(self):
        for bad in (dict(P="one"),dict(self.refs, L="one"),dict(self.refs, A="four"),
                    dict(self.refs, P=""),dict(self.refs, P="x"*161)):
            self.review.data["documents"] = bad
            with self.assertRaisesRegex(Unavailable, "distinct"):
                drills._records(self.review, self.ctx, self.config)
        self.review.data["documents"] = self.refs
        for bad in (dict(title=""),dict(text=""),dict(title="t"*101),dict(ref="K")):
            self.ctx.history.return_value[0].data = dict(dict(ref="P",title="ok",text="ok"), **bad)
            with self.assertRaisesRegex(Unavailable, "invalid drill"):
                drills._records(self.review, self.ctx, self.config)

    def test_unsupported_citations(self):
        docs = drills._records(self.review, self.ctx, self.config)
        for bad in ({"read":[]},{"read":"P"}, {"read":["L"], "extra":1}):
            self.ctx.investigate.return_value = bad
            with self.assertRaises(Unavailable):
                drills._judge(self.ctx, "q", docs)
        for refs in ("PRL", ["P", "R", None], ["P", "R", "L", "P"], ["P", "R", "Z"]):
            self.ctx.investigate.return_value = dict(decision="gap",reason="invalid",citations=refs)
            with self.assertRaises(Unavailable):
                drills._judge(self.ctx, "q", docs)


class ComplaintBoundaries(unittest.TestCase):
    def setUp(self):
        rows = list(events("B"))
        self.start,self.one,self.two = rows[:3]
        self.tick = rows[-3]
        self.review = replace(rows[-1], data=dict(rows[-1].data, messages=["m0","m1"]))

    def test_invalid_contact_and_missing_model(self):
        for invalid in (dict(client=""), dict(message=""), dict(verified="yes"),
                        dict(text="x"*2001), dict(client="c"*161)):
            row = replace(self.one, data=dict(self.one.data, **invalid))
            self.assertEqual(run([self.start, row])[-1]["status"], "unknown")
        valid = replace(self.one, data=dict(self.one.data, text="x"*2000))
        result = run([self.start,valid],model=None)
        self.assertEqual(result[-1]["details"]["fallback"], ["m0"])

    def test_downtime_observations(self):
        duplicate = replace(self.tick, id="new-check")
        self.assertEqual(run([self.start,self.tick,duplicate])[-1]["status"], "quiet")
        at_start = replace(self.tick, occurred=self.start.occurred)
        self.assertEqual(run([self.start,at_start])[-1]["status"], "quiet")
        stale = replace(self.tick, occurred=self.start.occurred-1)
        self.assertEqual(run([self.start,stale])[-1]["status"], "unknown")
        for patch in (dict(service=""),dict(symptom=""),dict(supports_critical_or_important=1)):
            self.assertEqual(run([replace(self.start,data=dict(self.start.data,**patch))])[0]["status"],"unknown")

    def test_review_requires_available_evidence(self):
        rows = [self.start, self.one, self.two, self.tick]
        for offset,expected in ((-1,"unknown"),(0,"escalate")):
            assessment = replace(self.review, occurred=self.two.available + offset)
            self.assertEqual(run([*rows,assessment])[-1]["status"],expected)


class PackExamples(unittest.TestCase):
    def test_recorded_judge_identity(self):
        from packs.dora.recovery_testing.demo import events as cases, run as judge_drills
        rows = [e for e in cases() if e.entity == "DR-01-v1"]
        self.assertIn("supplied the missing",judge_drills(rows,judge="a")[0]["details"]["reason"])
        self.assertIn("duty manager",judge_drills(rows,judge="b")[0]["details"]["reason"])

    def test_unrelated_signal_decisions_fail_verification(self):
        from packs.dora.supplier_drift.supplier_context import verify
        findings = [dict(event="PORTAL-1",details={"gaps":[{"basis":"material"}]}),
                    dict(event="BCP-1",details={"gaps":[{"basis":"fallback_lost"}],"signals":[0]*6})]
        for status,requests in [("open",["q"]),("quiet",[])]:
            with self.assertRaisesRegex(RuntimeError,"Unexpected"):
                verify([{}, {}, dict(status=status,requests=requests)],findings)


class CaseTransitions(unittest.TestCase):
    def test_followup_review_at_same_timestamp(self):
        rows = list(events("B"))
        approval = replace(rows[-1], data=dict(rows[-1].data, messages=["m0","m1"]))
        initial = replace(approval, id="first", data=dict(approval.data,confirmed=False))
        result = run([*rows[:3],rows[-2],initial,approval])
        self.assertEqual(result[-1]["details"]["stage"], "major")
        orphan = run([rows[1]])[0]
        self.assertEqual(orphan["status"],"unknown")
        self.assertIn("Missing outage",orphan["reason"])

    def test_reject_ambiguous_request_for_documents(self):
        ctx = Mock()
        records = {key:SimpleNamespace(data=dict(text="note",title="title")) for key in "PRLA"}
        for request in ({"read":"A"},{"read":["A"],"unexpected":1},{"read":[]}):
            ctx.investigate.return_value = request
            with self.assertRaisesRegex(Unavailable,"Invalid request"):
                drills._judge(ctx,"question",records)

    def test_population_includes_every_affected_party(self):
        folder = PACK / "recurring_incidents"
        rows = list(read_events(folder/"fixtures/events.jsonl"))
        sample = rows[1]
        sample.data.update(states=sorted(incidents.EU),counterparts=["bank"])
        incidents.validate(sample)
        base = dict(rows[-1].data, clients=len(sample.data["clients"]),counterparts=1)
        result = incidents.evaluate([sample],base,settings(folder.name)["thresholds"])
        self.assertEqual(result["totals"]["states"],len(incidents.EU))

    def test_intervals_touch_but_must_not_overlap(self):
        folder = PACK / "recurring_incidents"
        rows = list(read_events(folder/"fixtures/events.jsonl"))
        review = rows[-1]
        spec = incidents.compile_sensor(settings(folder.name))
        end = review.available
        first = replace(rows[1],occurred=end-7200,available=end)
        second = replace(first,id="second",occurred=end-3600)
        ctx = Mock(now=end)
        ctx.investigate.return_value = {"groups":[dict(ids=[first.id,second.id],cause="router")]}
        ctx.history.return_value = [first,second]
        self.assertIsNone(spec.observe(review,ctx))
        for offset,reason in [(-1,"Overlapping"),(1,"Unfinished")]:
            ctx.history.return_value = [first,replace(second,occurred=second.occurred+offset)]
            with self.assertRaisesRegex(Unavailable,reason):
                spec.observe(review,ctx)

    def test_supplier_response_must_be_a_complete_list(self):
        ctx = Mock()
        item = dict(id="A",impact="routine",reason="optional")
        for reply in (dict(reviews=(item,)), dict(reviews=[]), dict(reviews=[item], extra=True)):
            ctx.investigate.return_value = reply
            self.assertEqual(supplier.analyze(ctx,dict(question="q"),{},["A"])[1],"unavailable")

    def test_department_decline_never_counts_as_growth(self):
        row = SimpleNamespace(type="supplier.signal",data=dict(
            metric="departments",workflow="A"*80,before=6,after=5))
        self.assertFalse(signals.normalize(row,settings("supplier_drift")["signals"])[-1])

    def test_supplier_export_is_json_lines(self):
        import runpy
        from contextlib import redirect_stdout
        from io import StringIO
        import json
        output = StringIO()
        with redirect_stdout(output):
            runpy.run_path(str(PACK/"supplier_drift/supplier_context.py"),run_name="__main__")
        messages = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(messages[-1]["id"],"BCP-1")
