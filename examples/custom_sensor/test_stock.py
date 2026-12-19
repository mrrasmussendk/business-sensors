"""Run from this directory after installing both packages."""
import unittest
from pathlib import Path

from business_sensors import backtest, load_sensor
from business_sensors.cli.projects import read_events


class Stock(unittest.TestCase):
    def test_threshold(self):
        pack = Path(__file__).parent / "stock_alert"
        report = backtest(load_sensor(pack / "sensor.yaml"), read_events(pack / "fixtures/events.jsonl"))
        self.assertEqual(report["counts"], {"quiet": 1, "open": 1})
        self.assertEqual(report["findings"][0]["event"], "second")
