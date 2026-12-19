from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pika

from .worker import Delivery, _Transport


BLOCKED_TIMEOUT = 30
PERSISTENT = 2


class RabbitMQ(_Transport):
    """Pika blocking connection, durable queues and publisher confirms."""
    def __init__(self, source, target, *, connection: "pika.BlockingConnection"):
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
            params.blocked_connection_timeout = BLOCKED_TIMEOUT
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
                                       content_type="application/json", delivery_mode=PERSISTENT))

    def close(self):
        if self.connection.is_open:
            self.connection.close()
