"""A trusted application binds one read-only document per provider."""
from typing import Protocol


class KnowledgeProvider(Protocol):
    def read(self) -> dict:
        """Return a JSON object or raise Unavailable."""
        ...
