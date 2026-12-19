"""Public runtime and transport behavior relied upon by third-party packs."""
from dataclasses import FrozenInstanceError, replace
from io import StringIO
import csv
import unittest
from unittest.mock import Mock, call

from business_sensors import ChatModel, Event, Finding, Registry, Runtime, backtest, sensor
from business_sensors.brokers import Delivery, Kafka, RabbitMQ, RedisStreams, run_worker
from business_sensors.connectors.exports import csv_rows, project
from business_sensors.core import Context, encode

SAMPLE = Event("id","topic","bank","case",0,0,{})


@sensor("review","topic")
def review(event, ctx):
    return Finding("evidence", 2, "Review event")


class Contracts(unittest.TestCase):
    def test_time_and_identity(self):
        for invalid in [dict(occurred=False), dict(available=False), dict(occurred=-1),
                        dict(occurred=1), dict(data=[]), dict(id=" "), dict(type=3)]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replace(SAMPLE, **invalid)
        self.assertEqual(replace(SAMPLE, available=5).occurred, 0)
        self.assertEqual(encode({"z":0,"a":1}), '{"a":1,"z":0}')
        with self.assertRaises(ValueError):
            encode(float("nan"))

    def test_immutable_envelopes(self):
        reg = Registry()
        reg.register("example", "schema.json", review.observe)
        for obj,key in [(SAMPLE,"id"), (review,"name"), (Delivery(b"x",Mock()),"payload"),
                        (reg.resolve("example"),"schema")]:
            with self.subTest(field=key), self.assertRaises(FrozenInstanceError):
                setattr(obj, key, "changed")

    def test_invalid_sensor_contracts(self):
        for severity in (-1, 0, True, 4):
            with self.assertRaises(ValueError):
                Finding("case", severity, "check")
        for options in ({"cooldown":False},{"daily_calls":-1}):
            with self.assertRaises(ValueError):
                sensor("example","topic",**options)
        with self.assertRaises(ValueError):
            sensor("no-topic")

    def test_history_bounds(self):
        with Runtime([review]) as host:
            ctx = Context(host,review,SAMPLE)
            self.assertEqual(ctx.history("topic",limit=1,days=0), [])
            for invalid in (dict(limit=0),dict(limit=True),dict(days=False),dict(days=-1)):
                with self.assertRaises(ValueError):
                    ctx.history("topic",**invalid)

    def test_population_includes_silent_entities(self):
        with self.assertRaisesRegex(ValueError,"missing"):
            backtest(review,[SAMPLE],population={})
        truth = {("bank","case"):True}
        empty = backtest(review,[],population=truth)["coverage"]
        self.assertIsNone(empty["precision"])
        self.assertEqual(empty["never_triggered"], 1)
        full = backtest(review,[SAMPLE],population=truth)["coverage"]
        self.assertEqual(full["never_triggered"], 0)
        self.assertEqual(full["precision"], 1)

    def test_endpoint_limits(self):
        for endpoint in ("http://example.org","ftp://localhost","https:///no-host"):
            with self.assertRaises(ValueError):
                ChatModel(endpoint,"model")
        self.assertEqual(ChatModel("https://example.org","cloud").model,"cloud")

    def test_untrusted_registration(self):
        reg = Registry()
        for api,compiler in [("",dict),("  ", dict),(None, dict),("example",0)]:
            with self.assertRaises(ValueError):
                reg.register(api,"schema.json",compiler)
        with self.assertRaisesRegex(ValueError,"invalid pack"):
            reg.add_pack("bad","absent-path")

    def test_csv_refuses_ambiguous_values(self):
        for raw in ("", "a,a\n1,2", "a, \n1,2", "a,b\n1", "a\n1,2", 'a\n"missing'):
            with self.subTest(raw=raw), self.assertRaises((csv.Error, ValueError)):
                list(csv_rows(StringIO(raw)))
        for bad in (False, "1.5", " 1"):
            with self.assertRaises(ValueError):
                project({"n":bad},{"count":{"field":"n","as":"integer"}})


class TransportContracts(unittest.TestCase):
    def test_kafka_subscribes_once_and_requires_confirmation(self):
        consumer = Mock()
        consumer.poll.return_value = None
        writer = Mock()
        writer.flush.return_value = 0
        broker = Kafka("in","out",consumer=consumer, producer=writer)
        for _ in range(2):
            self.assertIsNone(broker.receive(1))
        consumer.subscribe.assert_called_once_with(["in"])
        with self.assertRaises(TimeoutError):
            broker.send(SAMPLE)

    def test_redis_waits_only_for_new_messages(self):
        client = Mock()
        client.xreadgroup.side_effect = [[(b"in",[])],[]]
        broker = RedisStreams("in","out",group="group",consumer="agent",client=client)
        self.assertIsNone(broker.receive(0.25))
        self.assertEqual([c.kwargs["block"] for c in client.xreadgroup.call_args_list],[None,250])
        for payload in (None, {b"wrong":b"value"}):
            client.xreadgroup.side_effect = [[(b"in", [(b"1",payload)])]]
            with self.assertRaises(ValueError):
                broker.receive(1)

    def test_rabbit_durable_declarations(self):
        connection = Mock()
        broker = RabbitMQ("a","b",connection=connection)
        self.assertEqual(broker.channel.queue_declare.call_args_list,
                         [call(queue="a",durable=True), call(queue="b",durable=True)])

    def test_zero_poll_timeout_is_invalid(self):
        with Runtime([]) as host, self.assertRaises(ValueError):
            run_worker(host,Mock(),timeout=0,limit=0)


class BacktestMetrics(unittest.TestCase):
    def test_precision_includes_false_positives(self):
        other = replace(SAMPLE, id="other",entity="second")
        population = {("bank","case"):True,("bank","second"):False}
        report = backtest(review,[SAMPLE,other],population=population)
        self.assertEqual(report["coverage"]["precision"],0.5)
        self.assertEqual(report["coverage"]["recall"],1.0)
