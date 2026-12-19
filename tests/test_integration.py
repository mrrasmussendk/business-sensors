"""Opt-in broker exercises. Use isolated local test services only."""
import json
import os
import unittest
from uuid import uuid4

from business_sensors import Runtime
from business_sensors.brokers import Kafka, RabbitMQ, RedisStreams, run_worker
from examples.retention import adoption
from test_brokers import EVENT


class RoundTrip(unittest.TestCase):
    def setUp(self):
        name = "test-"+uuid4().hex
        self.source,self.target,self.group = name+"-in",name+"-out",name

    def process(self,connect):
        with connect() as writer:
            writer.send(EVENT)
            writer.send(EVENT)
        with Runtime([adoption]) as host:
            self.assertEqual(run_worker(host,connect(),limit=2,timeout=20,stop_when_idle=True),2)
            self.assertFalse(host.pending())

    @unittest.skipUnless(os.getenv("TEST_REDIS"),"set TEST_REDIS")
    def test_redis(self):
        import redis
        url = os.environ["TEST_REDIS"]
        def connect():
            return RedisStreams.connect(url,self.source,self.target,group=self.group,consumer="stable")
        with redis.Redis.from_url(url) as client:
            self.addCleanup(client.delete,self.source,self.target)
            with connect() as first:
                first.send(EVENT)
                self.assertIsNotNone(first.receive(1))  # restart before XACK
            with Runtime([adoption]) as host:
                self.assertEqual(run_worker(host,connect(),limit=1,timeout=1,stop_when_idle=True),1)
            self.assertEqual(client.xpending(self.source,self.group)['pending'],0)
            self.assertEqual(json.loads(client.xrange(self.target)[0][1][b'payload'])['issue'],'inactive')
            client.delete(self.source,self.target)
            self.process(connect)
            self.assertEqual(client.xlen(self.target),1)

    @unittest.skipUnless(os.getenv("TEST_AMQP"),"set TEST_AMQP")
    def test_rabbit(self):
        def connect():
            return RabbitMQ.connect(os.environ["TEST_AMQP"],self.source,self.target)
        with connect() as reader:
            try:
                self.process(connect)
                _,_,body = reader.channel.basic_get(self.target,auto_ack=True)
                self.assertEqual(json.loads(body)['issue'],'inactive')
                self.assertIsNone(reader.channel.basic_get(self.target,auto_ack=True)[0])
            finally:
                for q in (self.source,self.target):
                    reader.channel.queue_delete(queue=q)

    @unittest.skipUnless(os.getenv("TEST_KAFKA"),"set TEST_KAFKA")
    def test_kafka(self):
        from confluent_kafka import Producer
        servers = os.environ["TEST_KAFKA"]
        if servers=="mock":
            cluster = Producer({"test.mock.num.brokers":1})
            node = next(iter(cluster.list_topics(timeout=5).brokers.values()))
            servers = f"{node.host}:{node.port}"
        def connect():
            return Kafka.connect(servers,self.source,self.target,group=self.group)
        self.process(connect)
        with Kafka.connect(servers,self.target,self.target+"-unused",group=self.group+"-check") as reader:
            item = reader.receive(20)
            self.assertIsNotNone(item)
            self.assertEqual(json.loads(item.payload)['issue'],'inactive')
            item.ack()
            self.assertIsNone(reader.receive(1))
