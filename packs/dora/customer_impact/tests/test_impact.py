from dataclasses import replace
import importlib.util
import tempfile
import unittest

from business_sensors import Runtime, load_sensor
from packs.dora.customer_impact.demo import PACK, SERVICE, START, events, run, scripted


@unittest.skipUnless(importlib.util.find_spec("yaml") and importlib.util.find_spec("jsonschema"),
                     "install the yaml extra")
class ImpactTests(unittest.TestCase):
    def setUp(self):
        self.rows = list(events("B"))
        self.start, self.one, self.two = self.rows[:3]
        self.boundary, self.tick, self.restore, self.review = self.rows[-4:]
        self.review = replace(self.review, data=dict(self.review.data, messages=["m0", "m1"]))

    def test_matched_scenarios(self):
        for case in "ABC":
            trace = run(list(events(case)))
            self.assertEqual(sum(len(t["requests"]) for t in trace), 4)
            self.assertFalse(any(t["status"] == "unknown" for t in trace))
            findings = [t for t in trace if "details" in t]
            if case != "B":
                self.assertEqual(findings, [])
                continue
            self.assertEqual([f["details"]["stage"] for f in findings], ["review","urgent","major"])
            self.assertEqual([f["event"] for f in findings], ["B-1", "B-check", "B-review"])
            self.assertEqual(findings[-1]["details"]["assessment"]["clients"], 167)
            self.assertEqual(findings[-1]["details"]["downtime_seconds"], 7620)

    def test_no_model_authority(self):
        rows = [self.start, self.one, self.two, self.tick, self.restore]
        for model in (lambda q,e: {"label":"related", "confirmed":True},
                      lambda q,e: {"label":"uncertain"}, None):
            trace = run(rows, model)
            self.assertEqual(trace[1]["details"]["uncertain"], ["m0"])
            self.assertEqual(trace[3]["details"]["stage"], "urgent")
            self.assertFalse(any(t.get("severity") == 3 for t in trace))

    def test_early_confirmation_waits_for_monitor(self):
        review = replace(self.review, occurred=START+930, available=START+930)
        trace = run([self.start, self.one, self.two, review, self.boundary, self.tick])
        self.assertEqual(trace[-2]["status"], "quiet")
        self.assertEqual(trace[-1]["details"]["stage"], "major")
        self.assertEqual(trace[-1]["details"]["downtime_seconds"], 7201)

    def test_restoration_stops_clock_even_for_late_contacts(self):
        restored = replace(self.restore, occurred=START+600, available=START+600)
        trace = run([self.start, restored, self.one, self.two, self.tick, self.review])
        self.assertEqual(trace[-2]["status"], "unknown")
        self.assertFalse(any(t.get("severity", 0) > 1 for t in trace))

    def test_filters_and_verified_bypass(self):
        def fail(q, e):
            self.fail("Unexpected model call")
        other = replace(self.one, id="other", data=dict(self.one.data, service="cards"))
        verified = [replace(e, data=dict(service=SERVICE, verified="related",
                                          client=e.data["client"], message=e.data["message"]))
                    for e in [self.one, self.two]]
        trace = run([self.start, other, *verified, self.tick, self.review], fail)
        self.assertEqual(trace[-1]["details"]["stage"], "major")
        self.assertEqual(trace[-1]["details"]["related"], ["m0", "m1"])
        noncritical = replace(self.start, data=dict(self.start.data, supports_critical_or_important=False))
        self.assertTrue(all(t["status"] == "quiet" for t in run([noncritical, self.one], fail)))

    def test_reject_invalid_approvals_and_duplicate_clients(self):
        for updates in (dict(messages=["m0","foreign"]),dict(messages=["m0","m0"]),
                        dict(confirmed="true"),dict(visibility=""),dict(reviewer="")):
            invalid = replace(self.review, data=dict(self.review.data, **updates))
            rows = [self.start,self.one,self.two,self.tick,invalid]
            self.assertEqual(run(rows)[-1]["status"], "unknown")
        same = replace(self.two, data=dict(self.two.data, client=self.one.data["client"]))
        self.assertEqual(run([self.start,self.one,same,self.tick,self.review])[-1]["status"], "unknown")

    def test_negative_review_and_new_evidence(self):
        decline = replace(self.review, data=dict(self.review.data, confirmed=False))
        extra = replace(self.rows[3], available=decline.available+1)
        trace = run([self.start,self.one,self.two,self.tick,decline,extra])
        self.assertEqual(trace[-2]["status"], "quiet")
        self.assertEqual(trace[-1]["status"], "quiet")
        more = replace(self.rows[4], available=extra.available+1)
        updated = run([self.start,self.one,self.two,self.tick,decline,extra,more])[-1]
        self.assertEqual(updated["details"]["stage"], "urgent")
        self.assertEqual(updated["details"]["related"], ["m2", "m3"])

    def test_restart_replay_and_privacy(self):
        spec = load_sensor(PACK / "sensor.yaml")
        def judge(q, evidence):
            self.assertEqual(set(evidence), {"text", "symptom"})
            return scripted(q, evidence)
        with tempfile.TemporaryDirectory() as tmp:
            with Runtime([spec], tmp+"/case.db", model=judge) as host:
                host.ingest(self.start)
                host.ingest(self.one)
                self.assertEqual(host.ingest(self.one), [])
                self.assertEqual(host.ingest(replace(self.one,id="copy"))[0]["status"], "quiet")
            with Runtime([spec], tmp+"/case.db", model=judge) as host:
                row = host.ingest(self.two)[0]
                self.assertNotIn(self.one.data["text"], str(row))
                records = host.recordings()
            with Runtime([spec], records=records) as host:
                for e in [self.start,self.one,self.two]:
                    replay = host.ingest(e)
                self.assertEqual(replay, [row])
