"""Resolve a fact at ingestion. Replay only reads the captured evidence."""
import hmac
from ..cli.evidence_key import capture_key

from math import isfinite
from dataclasses import asdict, dataclass, replace
from typing import Protocol

from .events import Event, encode, nonempty
from .findings import Unavailable


@dataclass(frozen=True)
class Fact:
    value: str
    citation: str
    valid_from: float
    recorded_at: float
    valid_to: float | None = None

    def visible(self, event: Event) -> bool:
        nonempty(self.value, self.citation)
        times = [self.valid_from, self.recorded_at]
        if self.valid_to is not None:
            times.append(self.valid_to)
            if event.occurred >= self.valid_to:
                return False
        if any(type(t) not in (int, float) or not isfinite(t) or t < 0 for t in times):
            raise ValueError("Expected UTC seconds")
        return self.valid_from <= event.occurred and self.recorded_at <= event.available


class TemporalFactProvider(Protocol):
    def read(self, event: Event, attribute: str) -> Fact:
        """Return one cited fact for this tenant and entity or raise Unavailable."""
        ...


@dataclass
class FixtureFacts:
    history: dict

    def read(self, event: Event, attribute: str) -> Fact:
        rows = self.history.get((event.tenant, event.entity, attribute), ())
        visible = [row for row in rows if row.visible(event)]
        if not visible:
            raise Unavailable("No visible fact")
        latest = max((row.valid_from, row.recorded_at) for row in visible)
        matches = [row for row in visible if (row.valid_from, row.recorded_at) == latest]
        if len(matches) != 1:
            raise Unavailable("Ambiguous revisions")
        return matches[0]


def capture(event: Event, attribute: str, provider: TemporalFactProvider) -> Event:
    """Only trusted ingestion code may create snapshots. Preserve the source event."""
    nonempty(attribute)
    try:
        fact = provider.read(event, attribute)
        if not isinstance(fact, Fact):
            raise Unavailable("Expected a cited fact")
        if not fact.visible(event):
            raise Unavailable("Evidence outside decision window")
        evidence = dict(attribute=attribute, fact=asdict(fact))
    except (Unavailable, ValueError, TypeError, OSError) as exc:
        evidence = dict(attribute=attribute, abstention=str(exc) if isinstance(exc, Unavailable) else "Invalid or unavailable evidence")
    return seal(event, evidence, key=capture_key())


def seal(event: Event, evidence: dict, *, key: bytes) -> Event:
    original = asdict(event)
    stamp = hmac.digest(key, encode([original, evidence]).encode(), "sha256").hex()
    return replace(event, data=dict(source=original["data"], evidence=evidence, fingerprint=stamp))


def unseal(event: Event) -> dict:
    data = event.data
    source = replace(event, data=data["source"])
    evidence = data["evidence"]
    expected = hmac.digest(capture_key(), encode([asdict(source), evidence]).encode(), "sha256").hex()
    if not hmac.compare_digest(expected, data["fingerprint"]):
        raise Unavailable("Snapshot mismatch")
    return evidence


def evidence_at(event: Event, attribute: str) -> Fact:
    evidence = unseal(event)
    if evidence["attribute"] != attribute:
        raise Unavailable("Wrong attribute")
    if "abstention" in evidence:
        raise Unavailable(evidence["abstention"])
    fact = Fact(**evidence["fact"])
    if not fact.visible(event):
        raise Unavailable("Invalid evidence window")
    return fact
