"""Regression cases for the distinction between reviews and positive predictions."""
from contextlib import redirect_stdout, redirect_stderr
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from business_sensors import Event, Finding, Runtime, Variant, backtest, compare, load_sensor, sensor
from business_sensors.cli.main import main
from business_sensors.extensions.declarative import _compile

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "packs/dora/discovery"
EVENT = Event(**json.loads((PACK / "fixtures/events.jsonl").read_text().splitlines()[0]))
LABELS = {(EVENT.tenant, EVENT.entity): True}
ANSWERS = json.loads((PACK / "fixtures/answers.json").read_text())


def invoke(*args):
    with patch("sys.argv", ["sensors", "backtest", "dora/discovery", *args]), redirect_stdout(StringIO()) as out:
        main()
    return json.loads(out.getvalue())


@sensor("monitor", EVENT.type, cooldown=10)
def monitor(event, ctx):
    return Finding("risk", 1, "review", uncertain=event.data.get("unresolved", False))


class Evaluation(unittest.TestCase):
    def setUp(self):
        self.spec = load_sensor(PACK / "sensor.yaml")

    def test_missing_is_review_only(self):
        report = backtest(self.spec, [EVENT], population=LABELS)
        metrics = report["coverage"]
        self.assertEqual(report["workload"]["uncertain_reviews"], 1)
        self.assertEqual(metrics["observed_hits"], 0)
        self.assertEqual(metrics["review_hits"], 1)
        self.assertEqual(metrics["abstained_positives"], 1)
        self.assertIsNone(metrics["precision"])
        self.assertEqual(metrics["recall"], 0)
        self.assertEqual(metrics["unknown_entities"], 1)
        self.assertEqual(report["usage"]["unanswered"], 1)

    def test_positive_and_negative_roster(self):
        roster = {**LABELS, ("other", EVENT.entity): False, ("other", "silent"): True,
                  ("other", "ordinary"): False, ("other", "uncertain"): False}
        other = replace(EVENT, tenant="other")
        unknown = replace(other, id="unknown", entity="uncertain", data=dict(unresolved=True))
        events = [EVENT, other, unknown, replace(unknown, id="repeat")]
        report = backtest(monitor, events, population=roster)
        self.assertEqual(report["workload"], dict(reviews=3, uncertain_reviews=1, detection_reviews=2,
                                                   suppressed=1, unknown=0))
        c = report["coverage"]
        self.assertEqual((c["true_positives"], c["false_positives"], c["false_negatives"], c["true_negatives"]),
                         (1, 1, 1, 1))
        self.assertEqual((c["abstained_entities"], c["abstained_positives"]), (1, 0))
        self.assertEqual((c["precision"], c["recall"]), (.5, .5))
        self.assertEqual(c["never_triggered"], 2)

    def test_fixed_cutoff_and_new_model(self):
        old = Variant(self.spec, ANSWERS, cost_per_call_micros=11)
        new = replace(old, model_id="different")
        later = replace(EVENT, id="later", available=EVENT.available+1)
        reports = compare({"old": old, "new": new}, iter([later, EVENT]), LABELS, EVENT.available)
        self.assertEqual(reports["old"]["coverage"]["precision"], 1)
        self.assertEqual(reports["new"]["coverage"]["observed_hits"], 0)
        self.assertEqual(reports["old"]["usage"]["estimated_cost_micros"], 33)
        self.assertEqual(reports["new"]["usage"]["live_calls"], 0)
        self.assertEqual(reports["old"]["usage"]["replayed_answers"], 3)
        self.assertEqual(old.run([EVENT], cutoff=0)["trace"], [])

    def test_invalid_inputs(self):
        for price in (-1, True):
            with self.assertRaises(ValueError):
                Variant(self.spec, cost_per_call_micros=price).run([])
        for cutoff in (-1, False):
            with self.assertRaises(ValueError):
                Variant(self.spec).run([], cutoff=cutoff)
        for variants, cutoff in (({}, 0), ({"a": Variant(monitor)}, 0),
                                 ({"a": Variant(monitor), "b": Variant(monitor)}, None)):
            with self.assertRaises(ValueError):
                compare(variants, [], {}, cutoff)
        with self.assertRaises(ValueError):
            Finding("x", 1, "x", uncertain=1)
        with self.assertRaises(ValueError):
            backtest(monitor, [], population={("t", "e"): 1})

    def test_yaml_abstention(self):
        rule = dict(name="check", input=dict(event=EVENT.type, fields={"value": {"type": "integer"}}),
                    when={"all": [dict(field="value", op="eq", value=1)]},
                    judge=dict(question="review", fields=["value"], result="risk", uncertain_labels=["maybe"]),
                    output=dict(issue="risk", summary="risk", severity={"maybe": 1}))
        with Runtime([_compile(rule)], model=lambda q, e: {"risk": "maybe"}) as host:
            row, = host.ingest(replace(EVENT, data={"value": 1}))
            self.assertTrue(row["uncertain"])
        rule["output"]["severity"]["maybe"] = 0
        with self.assertRaises(ValueError):
            _compile(rule)

    def test_cli_comparison(self):
        with tempfile.TemporaryDirectory() as work:
            missing = Path(work) / "missing.json"
            missing.write_text("{}")
            result = invoke("--against", "dora/discovery", "--against-records", str(missing),
                            "--cutoff", str(EVENT.available), "--cost-per-call-micros", "7")
            self.assertEqual(result["baseline"]["usage"]["estimated_cost_micros"], 21)
            self.assertEqual(result["candidate"]["workload"]["uncertain_reviews"], 1)

    def test_invalid_comparison(self):
        with redirect_stderr(StringIO()):
            for args in (("--against", "dora/discovery"), ("--against-model-id", "other"),
                         ("--against-records", "records.json")):
                with self.assertRaises(SystemExit):
                    invoke(*args)

    def test_variant_and_first_detection(self):
        plan = Variant(self.spec, ANSWERS)
        with self.assertRaises(AttributeError):
            plan.model_id = "other"
        retry = replace(EVENT, id="retry")
        report = plan.run([EVENT, retry], LABELS)
        self.assertEqual(report["first_detections"], [dict(tenant=EVENT.tenant, entity=EVENT.entity, at=EVENT.available)])
        self.assertEqual(report["coverage"]["abstained_entities"], 0)
        self.assertEqual(report["usage"]["unanswered"], 1)
        self.assertEqual(report["workload"]["detection_reviews"], 1)

    def test_cli_price_and_model_options(self):
        result = invoke("--against", "dora/discovery", "--against-model-id", "changed", "--cutoff", "0")
        self.assertEqual(result["candidate"]["model_id"], "changed")
        self.assertEqual(result["baseline"]["model_id"], "fixture-v1")
        with redirect_stderr(StringIO()):
            for option in ("--cutoff", "--cost-per-call-micros", "--against"):
                with patch("sys.argv", ["sensors", "simulate", "dora/discovery", option, "1"]):
                    with self.assertRaises(SystemExit):
                        main()

    def test_review_packs_explicitly_abstain(self):
        for name in ("customer_impact", "recovery_testing", "forgotten_lessons", "supplier_drift"):
            path = PACK.parent / name
            rows = [Event(**json.loads(line)) for line in (path / "fixtures/events.jsonl").read_text().splitlines()]
            report = backtest(load_sensor(path / "sensor.yaml"), rows)
            self.assertTrue(any(f["uncertain"] for f in report["findings"]), name)
            for finding in report["findings"]:
                details = finding["details"]
                if name == "customer_impact":
                    self.assertEqual(finding["uncertain"], details["stage"] in ("review", "urgent"))
                if name == "supplier_drift":
                    self.assertEqual(finding["uncertain"], {g["basis"] for g in details["gaps"]} == {"uncertain"})

    def test_supplier_signal_abstention(self):
        from packs.dora.supplier_drift.supplier_context import scenario
        report = backtest(load_sensor(PACK.parent / "supplier_drift/sensor.yaml"), scenario())
        self.assertEqual([r["uncertain"] for r in report["findings"] if "signals" in r["details"]][-2:],
                         [True, False])

    def test_confirmed_after_review_is_not_suppressed(self):
        unsure = replace(EVENT, data={"unresolved": True})
        confirmed = replace(EVENT, id="confirmed", available=EVENT.available+1)
        report = backtest(monitor, [unsure, confirmed], population=LABELS)
        self.assertEqual(report["counts"], {"open": 1, "escalate": 1})
        self.assertEqual(report["coverage"]["true_positives"], 1)
        self.assertEqual(report["coverage"]["abstained_entities"], 0)
        self.assertEqual(report["first_detections"][0]["at"], confirmed.available)

    def test_multiple_reviews_one_detection_per_entity(self):
        again = replace(EVENT, id="later", available=EVENT.available+10)
        report = backtest(monitor, [EVENT, again], population=LABELS)
        self.assertEqual(report["first_detections"][0]["at"], EVENT.available)
        self.assertEqual(report["coverage"]["observed_hits"], 1)
        self.assertEqual(report["workload"]["reviews"], 2)
        self.assertIsNone(report["usage"]["answer_rate"])
