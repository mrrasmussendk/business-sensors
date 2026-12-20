"""Adapter for a tenant-bound Orlog exact-key recall callable."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from ..core import Event, Unavailable, nonempty
from ..core.temporal import Fact


def iso(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def seconds(value: str) -> float:
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise Unavailable("Expected a timestamp with timezone")
    return stamp.timestamp()


@dataclass
class OrlogFacts:
    tenant: str
    recall: Callable

    @classmethod
    def from_runtime(cls, tenant, runtime):
        from orlog.errors import OrlogError
        from orlog.server_tools import recall_tool

        def lookup(key, **times):
            try:
                return recall_tool(runtime, key, **times)
            except OrlogError as exc:
                raise Unavailable("Orlog unavailable") from exc

        return cls(tenant, lookup)

    def read(self, event: Event, attribute: str) -> Fact:
        nonempty(attribute)
        key = f"{event.entity}.{attribute}"
        if event.tenant != self.tenant or "." in attribute or any(c.isspace() for c in key):
            raise Unavailable("Invalid workspace or fact key")
        try:
            answer = self.recall(key, as_of=iso(event.occurred), known_as_of=iso(event.available))
            if answer["verified"] is not True or answer["abstained"] is not False:
                raise Unavailable("Orlog abstained")
            if seconds(answer["as_of"]) != event.occurred:
                raise Unavailable("Wrong effective time")
            name, value = answer["claim"].split(" = ", 1)
            if name != key:
                raise Unavailable("Unexpected claim")
            row, = answer["citations"]
            end = row["valid_to"]
            return Fact(value, row["event_id"], seconds(row["valid_from"]), seconds(row["recorded_at"]),
                        seconds(end) if end is not None else None)
        except (KeyError, AttributeError, TypeError, OverflowError, ValueError) as exc:
            raise Unavailable("Invalid Orlog response") from exc
