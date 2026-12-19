from dataclasses import dataclass
import hashlib
import json

DAY = 86400


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def nonempty(*values):
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError("Expected nonempty strings")


@dataclass(frozen=True)
class Event:
    id: str
    type: str
    tenant: str
    entity: str
    occurred: int
    available: int
    data: dict

    def __post_init__(self):
        nonempty(self.id, self.type, self.tenant, self.entity)
        if (type(self.occurred) is not int or type(self.available) is not int
                or not 0 <= self.occurred <= self.available or not isinstance(self.data, dict)):
            raise ValueError("Expected a JSON object and ordered UTC epoch seconds")
