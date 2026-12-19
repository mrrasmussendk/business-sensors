from .worker import Delivery, _Transport
from ..core import nonempty


MILLISECONDS = 1000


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
                block=max(1,int(timeout*MILLISECONDS)) if cursor==">" else None)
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
