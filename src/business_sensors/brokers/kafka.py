from .worker import Delivery, _Transport


FLUSH_TIMEOUT = 30


class Kafka(_Transport):
    """Confluent Python client. Config accepts shared librdkafka properties."""
    def __init__(self, source, target, *, consumer, producer):
        super().__init__(source, target)
        self.consumer, self.producer = consumer, producer
        self._subscribed = False

    @classmethod
    def connect(cls, servers, source, target, *, group, config=None):
        from confluent_kafka import Consumer, Producer
        common = {**(config or {}), "bootstrap.servers": servers}
        producer = Producer({**common, "acks":"all", "enable.idempotence":True})
        consumer = Consumer({**common, "group.id":group, "enable.auto.commit":False,
                             "enable.auto.offset.store":False, "auto.offset.reset":"earliest"})
        try:
            adapter = cls(source, target, consumer=consumer, producer=producer)
            return adapter
        except BaseException:
            consumer.close()
            raise

    def receive(self, timeout):
        if not self._subscribed:
            self.consumer.subscribe([self.source])
            self._subscribed = True
        msg = self.consumer.poll(timeout)
        if msg is None:
            return None
        if msg.error():
            raise RuntimeError(str(msg.error()))

        def ack():
            offsets = self.consumer.commit(message=msg, asynchronous=False)
            for offset in offsets:
                if offset.error:
                    raise RuntimeError(str(offset.error))
        return Delivery(msg.value(), ack)

    def _write(self, topic, key: str, body):
        reports = []
        self.producer.produce(topic, value=body, key=key.encode(),
                              on_delivery=lambda err, msg: reports.append(err))
        if self.producer.flush(FLUSH_TIMEOUT) or not reports:
            raise TimeoutError("Kafka delivery unconfirmed")
        if reports[0] is not None:
            raise RuntimeError(str(reports[0]))

    def close(self):
        self.consumer.close()
