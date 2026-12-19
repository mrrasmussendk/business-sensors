"""Synchronous, single-writer transport adapters. SDKs load only on connection."""
from dataclasses import asdict, dataclass
import json
from typing import Callable, Protocol

from .core import Event, Runtime, encode, nonempty


@dataclass(frozen=True)
class Delivery:
    payload: bytes
    ack: Callable[[], None]


class Broker(Protocol):
    def receive(self, timeout: float) -> Delivery | None: ...
    def publish(self, finding: dict) -> None: ...
    def send(self, event: Event) -> None: ...
    def close(self) -> None: ...


def drain(host: Runtime, broker: Broker):
    """Leave a finding pending unless the publishing call confirmed success."""
    for finding in host.pending():
        broker.publish(finding)
        host.acknowledge(finding["finding_id"])


def run_worker(host: Runtime, broker: Broker, *, timeout=1.0, limit=None,
               on_result=None, stop_when_idle=False):
    """Consume sequentially. On any failure exit and close this consumer.

    Never skip ahead on an error. Reconnect before retrying. The host belongs
    to the caller. A limit counts inbound deliveries, including duplicates.
    """
    count = 0
    try:
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        drain(host, broker)
        while limit is None or count < limit:
            item = broker.receive(timeout)
            if item is None:
                if stop_when_idle:
                    break
                continue
            doc = json.loads(item.payload)
            if not isinstance(doc, dict):
                raise ValueError("expected an event object")
            results = host.ingest(Event(**doc))
            if on_result:
                for result in results:
                    on_result(result)
            drain(host, broker)
            item.ack()
            count += 1
        return count
    finally:
        broker.close()


class _Transport:
    def __init__(self, source, target):
        nonempty(source, target)
        if source == target:
            raise ValueError("Use separate event and finding destinations")
        self.source, self.target = source, target

    def send(self, event):
        # Keep each tenant on one Kafka partition for the runtime's clock.
        self._write(self.source, event.tenant, encode(asdict(event)).encode())

    def publish(self, finding):
        self._write(self.target, finding["finding_id"], encode(finding).encode())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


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

    def _write(self, topic, key, body):
        reports = []
        self.producer.produce(topic, value=body, key=key.encode(),
                              on_delivery=lambda err, msg: reports.append(err))
        if self.producer.flush(30) or not reports:
            raise TimeoutError("Kafka delivery unconfirmed")
        if reports[0] is not None:
            raise RuntimeError(str(reports[0]))

    def close(self):
        self.consumer.close()


class RabbitMQ(_Transport):
    """Pika blocking connection, durable queues and publisher confirms."""
    def __init__(self, source, target, *, connection):
        super().__init__(source, target)
        self.connection = connection
        self.channel = connection.channel()
        for name in (source, target):
            self.channel.queue_declare(queue=name, durable=True)
        self.channel.confirm_delivery()

    @classmethod
    def connect(cls, url, source, target):
        import pika
        params = pika.URLParameters(url)
        if params.blocked_connection_timeout is None:
            params.blocked_connection_timeout = 30
        conn = pika.BlockingConnection(params)
        try:
            return cls(source, target, connection=conn)
        except BaseException:
            if conn.is_open:
                conn.close()
            raise

    def receive(self, timeout):
        method, _, body = self.channel.basic_get(queue=self.source, auto_ack=False)
        if method is None:
            self.connection.process_data_events(time_limit=timeout)
            return None
        return Delivery(body, lambda: self.channel.basic_ack(delivery_tag=method.delivery_tag))

    def _write(self, queue, key, body):
        from pika import BasicProperties
        # BlockingChannel raises NackError or UnroutableError in confirm mode.
        self.channel.basic_publish(exchange="", routing_key=queue, body=body,
                                   mandatory=True, properties=BasicProperties(
                                       content_type="application/json", delivery_mode=2))

    def close(self):
        if self.connection.is_open:
            self.connection.close()


class RedisStreams(_Transport):
    """Redis consumer group with one stable consumer per runtime database."""
    def __init__(self, source, target, *, client, group, consumer):
        super().__init__(source, target)
        nonempty(group, consumer)
        self.client, self.group, self.consumer = client, group, consumer

    @classmethod
    def connect(cls, url, source, target, *, group, consumer):
        import redis
        client = redis.Redis.from_url(url)
        try:
            adapter = cls(source, target, client=client, group=group, consumer=consumer)
            try:
                client.xgroup_create(source, group, id="0-0", mkstream=True)
            except redis.exceptions.ResponseError as exc:
                if not str(exc).startswith("BUSYGROUP"):
                    raise
            return adapter
        except BaseException:
            client.close()
            raise

    def receive(self, timeout):
        # Drain our own pending entries before reading fresh deliveries.
        for cursor in ("0", ">"):
            rows = self.client.xreadgroup(self.group, self.consumer,
                {self.source:cursor}, count=1,
                block=max(1,int(timeout*1000)) if cursor==">" else None)
            if rows and rows[0][1]:
                message_id, fields = rows[0][1][0]
                if not fields or b"payload" not in fields:
                    raise ValueError("Missing Redis payload or trimmed pending entry")
                def ack():
                    if self.client.xack(self.source, self.group, message_id) != 1:
                        raise RuntimeError("Redis entry was not pending")
                return Delivery(fields[b"payload"], ack)
        return None

    def _write(self, stream, key, body):
        if not self.client.xadd(stream, {"payload":body}):
            raise RuntimeError("Redis append unconfirmed")

    def close(self):
        self.client.close()
