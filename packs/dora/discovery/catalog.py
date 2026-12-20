"""Filter the trusted export before storage or inference."""
import re

from business_sensors import Event, Unavailable
from business_sensors.core import digest, encode, nonempty
from ..forgotten_lessons.sensor import FIELDS

MAX_DOCUMENTS = 32
MAX_BYTES = 24000
SERVICE_WEIGHT = 2


def eligible(row: dict, event: Event) -> bool:
    if not isinstance(row, dict):
        raise Unavailable("Malformed entry")
    if row.get("tenant") != event.tenant or row.get("status") != "approved":
        return False
    if set(row) != set(FIELDS):
        raise Unavailable("Invalid lesson fields")
    nonempty(row["id"], row["version"], row["service"], row["text"])
    start, end = row["published"], row["expires"]
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise Unavailable("Invalid publication window")
    return start <= event.available < end


def scoped(source: dict, event: Event, names: tuple) -> dict:
    if not isinstance(source, dict):
        raise Unavailable("Invalid catalog")
    result = {}
    ids = []
    for name in names:
        rows = source.get(name)
        if not isinstance(rows, list):
            raise Unavailable("Collection missing")
        selected = [row.copy() for row in rows if eligible(row, event)]
        ids.extend(row["id"] for row in selected)
        result[name] = sorted(selected, key=lambda row: row["id"])
    if len(set(ids)) != len(ids):
        raise Unavailable("Ambiguous active lesson")
    if not ids or len(ids) > MAX_DOCUMENTS:
        raise Unavailable("Empty or oversized search scope")
    return result


def payload(event: Event, catalog: dict, names: tuple) -> dict:
    text = event.data.get("procedure")
    nonempty(text)
    links = event.data.get("dependencies", [])
    if not isinstance(links, list):
        raise Unavailable("Expected service IDs")
    nonempty(*links)
    data = dict(procedure=text, dependencies=sorted(set(links)), catalog=scoped(catalog, event, names))
    if "lineage" in event.data:
        link = event.data["lineage"]
        if not isinstance(link, dict) or set(link) != {"previous", "approval", "lesson_id"}:
            raise Unavailable("Invalid reassessment lineage")
        nonempty(*link.values())
        if digest([event.tenant, link]) != event.id:
            raise Unavailable("Invalid revision ID")
        data["lineage"] = link.copy()
    if len(encode(data).encode()) > MAX_BYTES:
        raise Unavailable("Oversized evidence")
    return dict(data, fingerprint=digest([event.tenant, event.entity, event.available, data]))


WORDS = re.compile(r"\w{4,}")


def rank(event: Event, names: tuple) -> list:
    data = payload(event, event.data.get("catalog"), names)
    if data != event.data:
        raise Unavailable("Snapshot mismatch")
    services = {event.entity, *data["dependencies"]}
    query = set(WORDS.findall(data["procedure"].casefold()))
    ranked = []
    for name, rows in data["catalog"].items():
        for row in rows:
            overlap = len(query & set(WORDS.findall(row["text"].casefold())))
            score = overlap + (SERVICE_WEIGHT if row["service"] in services else 0)
            ranked.append(dict(row, collection=name, score=score))
    return sorted(ranked, key=lambda row: (-row["score"], row["id"]))
