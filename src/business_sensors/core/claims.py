"""One structured assertion per event. Verify once at the trusted capture boundary."""
from typing import Protocol

from .events import Event, nonempty
from .findings import Unavailable
from .temporal import capture_key, seal, unseal

REJECTED = ("EXPIRED", "NOT_YET_VALID", "UNSUPPORTED")
RESULTS = (*REJECTED, "VERIFIED", "NOT_FOUND", "ABSTAINED", "UNAVAILABLE", "INVALID")


class ClaimVerifier(Protocol):
    def verify(self, event: Event) -> str:
        """Check the supplied citation against independent evidence for this tenant."""
        ...


def capture_claim(event: Event, verifier: ClaimVerifier | None = None) -> Event:
    try:
        nonempty(event.data["attribute"], event.data["value"], event.data["citation"])
        result = verifier.verify(event) if verifier is not None else "UNAVAILABLE"
        if result not in RESULTS:
            result = "INVALID"
    except (Unavailable, ImportError, OSError):
        result = "UNAVAILABLE"
    except (ValueError, KeyError, TypeError):
        result = "INVALID"
    return seal(event, dict(verdict=result), key=capture_key())


def verdict_at(event: Event) -> str:
    evidence = unseal(event)
    result = evidence["verdict"]
    if result not in RESULTS:
        raise Unavailable("Unrecognized verification result")
    return result
