"""Optional, tenant-bound capture of Orlog receipts for structured claims."""
from dataclasses import dataclass, field
from pathlib import Path

from ..core import Event, nonempty
from ..core.claims import REJECTED
from ..core.temporal import capture_key, seal
from .orlog import iso


def receipt_data(receipt) -> dict:
    status, reason = receipt.decision.status, receipt.decision.reason
    nonempty(receipt.snapshot_id, reason)
    verdict = "INVALID"
    if (status, reason) == ("VERIFIED", "SUPPORTED"):
        verdict = "VERIFIED"
    elif status == "REJECTED" and reason in (*REJECTED, "NOT_FOUND"):
        verdict = reason
    elif status == "ABSTAINED":
        verdict = "ABSTAINED"
    return dict(verdict=verdict, reason=reason, snapshot_id=receipt.snapshot_id)


@dataclass(frozen=True)
class PostgresClaims:
    """Supply trusted configuration per tenant. Never read a DSN from an event."""
    tenant: str
    dsn: str = field(repr=False)
    ledger: Path

    def capture(self, event: Event) -> Event:
        if event.tenant != self.tenant:
            return seal(event, dict(verdict="INVALID"), key=capture_key())
        try:
            from orlog.errors import OrlogError
            from orlog.evidence import Claim, EvidenceLedger, Scope
            from orlog.postgres import PostgresEvidence
        except ImportError:
            return seal(event, dict(verdict="UNAVAILABLE"), key=capture_key())
        try:
            data = event.data
            nonempty(data["attribute"], data["citation"], data["value"])
            fields = (self.tenant, event.entity, data["attribute"], data["citation"], data["value"])
            if any(value != value.strip() for value in fields):
                raise ValueError("Noncanonical claim or scope")
            scope = Scope(tenant=self.tenant, entity=event.entity, attribute=data["attribute"])
            claim = Claim(scope=scope, value=data["value"], citation=data["citation"],
                          as_of=iso(event.occurred), known_as_of=iso(event.available))
            receipt = EvidenceLedger(self.ledger).capture(PostgresEvidence(self.dsn), claim)
            evidence = receipt_data(receipt)
        except (OrlogError, OSError, ImportError):
            evidence = dict(verdict="UNAVAILABLE")
        except (ValueError, KeyError, TypeError, OverflowError):
            evidence = dict(verdict="INVALID")
        return seal(event, evidence, key=capture_key())
