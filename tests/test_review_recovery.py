from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from business_sensors import Event, Runtime, Unavailable, load_sensor
from business_sensors.brokers.worker import drain
from business_sensors.core.claims import capture_claim, verdict_at
from business_sensors.core.temporal import seal

PACK = Path(__file__).resolve().parents[1] / "packs/dora/recurring_incidents"


class Recovery(TestCase):
    def setUp(self):
        self.events = [Event(**json.loads(line)) for line in (PACK / "fixtures/events.jsonl").read_text().splitlines()]
        self.spec = load_sensor(PACK / "sensor.yaml")
        self.last = self.events[-1]

    def test_outage_restart_ack_retry(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "host.db"
            with Runtime([self.spec], path, model=Mock(side_effect=TimeoutError("secret"))) as host:
                for event in self.events:
                    result = host.ingest(event)
                self.assertEqual(result[0]["status"], "unknown")
                self.assertNotIn("secret", str(result))
                self.assertEqual(host.ingest(self.last), [])
            answer = next(iter(json.loads((PACK / "fixtures/answers.json").read_text()).values()))
            with Runtime([self.spec], path, model=Mock(return_value=answer)) as host:
                review, = host.pending_reviews()
                broker = Mock()
                drain(host, broker)
                broker.publish.assert_called_once_with(review)
                self.assertFalse(host.pending_reviews())
                token = review["finding_id"]
                with self.assertRaises(ValueError):
                    host.retry(token, self.last.available - 1)
                row = host.retry(token, self.last.available)
                self.assertEqual((row["status"], row["original"]), ("open", self.last.id))
                with self.assertRaises(ValueError):
                    host.retry(token, self.last.available)

    def test_malformed_incident_stays_visible(self):
        self.events[1] = replace(self.events[1], data={})
        with Runtime([self.spec]) as host:
            for event in self.events:
                host.ingest(event)
            review, = host.pending_reviews()
            self.assertEqual(review["reason"], "Missing incident assessment flags")
            self.assertTrue(review["uncertain"])
            self.assertEqual(review["original"], self.last.id)
            broker = Mock()
            broker.publish.side_effect = OSError()
            with self.assertRaises(OSError):
                drain(host, broker)
            self.assertEqual(host.pending_reviews(), [review])

    def test_another_key_cannot_upgrade_a_rejection(self):
        raw = replace(self.last, data=dict(attribute="restore_test", value="passed", citation="R2"))
        with patch.dict("os.environ", BUSINESS_SENSORS_HMAC_KEY="02" * 32):
            original = capture_claim(raw, Mock(verify=Mock(return_value="UNSUPPORTED")))
            self.assertEqual(verdict_at(original), "UNSUPPORTED")
            forged = seal(raw, {"verdict": "VERIFIED"}, key=bytes.fromhex("03" * 32))
            with self.assertRaises(Unavailable):
                verdict_at(forged)
        with patch.dict("os.environ", BUSINESS_SENSORS_HMAC_KEY="01"):
            with self.assertRaises(ValueError):
                verdict_at(original)
