import json
import unittest
from unittest.mock import Mock
from business_sensors import Event, Runtime
from business_sensors.brokers import Delivery, Kafka, RabbitMQ, RedisStreams, run_worker
from examples.retention import adoption

EVENT = Event("e1","usage.changed","demo","A",10,10,{"drop_percent":100})
RAW = json.dumps(vars(EVENT)).encode()


class Brokers(unittest.TestCase):
    def setUp(self):
        self.host = Runtime([adoption])
        self.addCleanup(self.host.db.close)
        self.broker = Mock()
        self.broker.receive.return_value = Delivery(RAW,self.broker.ack)

    def test_confirm_then_ack(self):
        log = []
        self.broker.publish.side_effect = lambda f: log.append(self.host.pending()[0]==f)
        self.broker.ack.side_effect = lambda: log.append(not self.host.pending())
        self.assertEqual(run_worker(self.host,self.broker,limit=1),1)
        self.assertEqual(log,[True,True])

    def test_failed_publish_retries_before_redelivery(self):
        self.broker.publish.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            run_worker(self.host,self.broker)
        self.broker.ack.assert_not_called()
        self.broker.close.assert_called_once()
        expected, = self.host.pending()
        retry = Mock()
        retry.receive.return_value = Delivery(RAW,retry.ack)
        run_worker(self.host,retry,limit=1)
        retry.publish.assert_called_once_with(expected)
        retry.ack.assert_called_once()
        self.assertEqual(self.host.pending(),[])

    def test_malformed(self):
        self.broker.receive.return_value = Delivery(b'[]',self.broker.ack)
        with self.assertRaises(ValueError):
            run_worker(self.host,self.broker)
        self.broker.ack.assert_not_called()
        self.broker.close.assert_called_once()

    def test_failed_ack(self):
        self.broker.ack.side_effect = RuntimeError
        with self.assertRaises(RuntimeError):
            run_worker(self.host,self.broker)
        self.broker.receive.assert_called_once()
        self.assertEqual(self.host.ingest(EVENT),[])

    def test_kafka_commit_and_confirm(self):
        c,p = Mock(),Mock()
        msg = c.poll.return_value
        msg.error.return_value = None
        msg.value.return_value = RAW
        c.commit.return_value = [Mock(error=None)]
        p.produce.side_effect = lambda topic,**kw: kw["on_delivery"](None,None)
        p.flush.return_value = 0
        run_worker(self.host,Kafka("in","out",consumer=c,producer=p),limit=1)
        c.commit.assert_called_once_with(message=msg,asynchronous=False)
        self.assertEqual(json.loads(p.produce.call_args.kwargs['value'])['issue'],'inactive')
        c.close.assert_called_once()

    def test_kafka_error(self):
        p = Mock()
        p.produce.side_effect = lambda topic,**kw: kw["on_delivery"]("error",None)
        p.flush.return_value = 0
        with self.assertRaises(RuntimeError):
            Kafka("in","out",consumer=Mock(),producer=p).send(EVENT)

    def test_rabbit_ack(self):
        conn = Mock()
        ch = conn.channel.return_value
        ch.basic_get.return_value = Mock(delivery_tag=7),None,RAW
        broker = RabbitMQ("in","out",connection=conn)
        item = broker.receive(1)
        self.assertEqual(item.payload,RAW)
        ch.basic_get.assert_called_once_with(queue="in",auto_ack=False)
        ch.confirm_delivery.assert_called_once()
        ch.basic_ack.assert_not_called()
        item.ack()
        ch.basic_ack.assert_called_once_with(delivery_tag=7)

    def test_redis_pending_first(self):
        client = Mock()
        client.xreadgroup.return_value = [(b"in",[(b"1-0",{b"payload":RAW})])]
        client.xack.return_value = 1
        broker = RedisStreams("in","out",client=client,group="g",consumer="c")
        item = broker.receive(1)
        self.assertEqual(item.payload,RAW)
        self.assertEqual(client.xreadgroup.call_args.args[2],{"in":"0"})
        item.ack()
        client.xack.assert_called_once_with("in","g",b"1-0")

    def test_no_feedback_loop(self):
        with self.assertRaises(ValueError):
            Kafka("same","same",consumer=None,producer=None)

    def test_pika_publish_confirm_and_failure(self):
        try:
            import pika
        except ImportError:
            self.skipTest("requires pika")
        conn = Mock()
        ch = conn.channel.return_value
        adapter = RabbitMQ("in","out",connection=conn)
        adapter.send(EVENT)
        args = ch.basic_publish.call_args.kwargs
        self.assertTrue(args["mandatory"])
        self.assertEqual(args["properties"].delivery_mode,2)
        self.assertEqual(json.loads(args["body"]),vars(EVENT))
        ch.basic_publish.side_effect = pika.exceptions.NackError([])
        ch.basic_get.return_value = Mock(delivery_tag=1),None,RAW
        with self.assertRaises(pika.exceptions.NackError):
            run_worker(self.host,adapter,limit=1)
        ch.basic_ack.assert_not_called()
        self.assertEqual(len(self.host.pending()),1)
