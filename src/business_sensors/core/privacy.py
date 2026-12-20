"""Opt-in payload protection and explicit release of model evidence."""
from dataclasses import dataclass, field
import json
from typing import Callable

from .events import encode
from .findings import Unavailable


@dataclass(frozen=True)
class DataPolicy:
    cipher: object = field(default=None, repr=False)
    record_answers: bool = True
    endpoints: tuple[str, ...] | None = None
    redact: Callable | None = None

    @classmethod
    def protected(cls, key: bytes, *, endpoints=(), redact=None):
        from cryptography.fernet import Fernet

        return cls(Fernet(key), False, tuple(endpoints), redact)

    def pack(self, value):
        raw = encode(value)
        return raw if self.cipher is None else self.cipher.encrypt(raw.encode())

    def unpack(self, value):
        if self.cipher is None:
            return json.loads(value)
        return json.loads(self.cipher.decrypt(value))

    def release(self, model, evidence):
        copy = json.loads(encode(evidence))
        if self.endpoints is None:
            return copy
        if getattr(model, "endpoint", None) not in self.endpoints or self.redact is None:
            raise Unavailable("Model release denied")
        return self.redact(copy)
