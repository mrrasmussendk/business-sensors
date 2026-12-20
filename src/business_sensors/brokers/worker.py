"""Synchronous, single-writer transport adapters. SDKs load only on connection."""
from dataclasses import asdict, dataclass
import json
from typing import Callable, Protocol

from ..core import Event, Runtime, encode, nonempty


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
    for finding in host.pending() + host.pending_reviews():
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
