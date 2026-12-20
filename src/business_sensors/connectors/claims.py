"""Optional adapter for Orlog's deterministic Heimdall verifier."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from ..core import Event, Unavailable


@dataclass
class OrlogClaims:
    tenant: str
    read_events: Callable

    def visible(self, event: Event):
        if event.tenant != self.tenant:
            raise Unavailable("Wrong workspace")
        return [r for r in self.read_events() if r.recorded_at.timestamp() <= event.available]

    def verify(self, event: Event) -> str:
        from orlog.errors import OrlogError
        from orlog.heimdall import Heimdall, build_ground_truth
        from orlog.huginn import Assertion

        try:
            truth = build_ground_truth(self.visible(event))
        except OrlogError as exc:
            raise Unavailable("Cannot load Orlog evidence") from exc
        attribute = event.data["attribute"]
        citation = event.data["citation"]
        if citation in truth and not truth[citation].self_supported:
            return "INVALID"
        checked = datetime.fromtimestamp(event.available, timezone.utc)
        effective = datetime.fromtimestamp(event.occurred, timezone.utc)
        assertion = Assertion(query_id=event.id, citations=[citation], derived_at=effective,
                              derived_by="report", route="fresh",
                              claim=f"{event.entity}.{attribute} = {event.data['value']}")
        gate = Heimdall(truth, truth_version=f"{self.tenant}@{event.available}")
        result = gate.verify(assertion, effective, checked_at=checked)
        return "VERIFIED" if result.passed else result.failures[0].code
