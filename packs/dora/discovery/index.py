"""A tenant-local inverted index built at one evidence cutoff."""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from heapq import nsmallest
from typing import Callable

from business_sensors import Event, Unavailable
from business_sensors.core import digest, nonempty
from .catalog import MAX_DOCUMENTS, SERVICE_WEIGHT, WORDS, eligible
from .sensor import Discovery

MAX_OPEN = 100
SEMANTIC_WEIGHT = 4


@dataclass(frozen=True)
class Selection:
    catalog: dict

    def read(self) -> dict:
        return self.catalog


class LessonIndex:
    """Build from an authorized export. An encoder returns sparse concept IDs."""
    def __init__(self, spec: Discovery, source: dict, cutoff: Event, concepts: Callable | None = None):
        self.spec = spec
        self.cutoff = cutoff
        self.concepts = concepts
        self.rows = {}
        self.postings = defaultdict(set)
        for name in spec.collections:
            rows = source.get(name)
            if not isinstance(rows, list):
                raise Unavailable("Missing collection")
            for row in rows:
                if eligible(row, cutoff):
                    self._add(name, row)

    def _add(self, name: str, row: dict):
        key = row["id"]
        if key in self.rows:
            raise Unavailable("Duplicate active lesson")
        self.rows[key] = (name, row.copy())
        for token in self.features(row["text"], [row["service"]]):
            self.postings[token].add(key)

    def features(self, text: str, services: list) -> dict:
        words = {("word", word): 1 for word in WORDS.findall(text.casefold())}
        words.update({("service", name): SERVICE_WEIGHT for name in services})
        if self.concepts is not None:
            words.update({("concept", key): SEMANTIC_WEIGHT for key in self.concepts(text)})
        return words

    def search(self, event: Event, priority: str = "") -> Selection:
        if (event.tenant, event.available) != (self.cutoff.tenant, self.cutoff.available):
            raise Unavailable("Index belongs to another tenant or cutoff")
        links = event.data.get("dependencies", [])
        if not isinstance(links, list):
            raise Unavailable("Expected service IDs")
        text = event.data.get("procedure")
        nonempty(text, *links)
        scores = Counter()
        for token, weight in self.features(text, [event.entity, *links]).items():
            for key in self.postings.get(token, ()):
                scores[key] += weight
        if priority and priority not in scores:
            return Selection({})
        best = nsmallest(MAX_DOCUMENTS, scores, key=lambda key: (key != priority, -scores[key], key))
        catalog = {name: [] for name in self.spec.collections}
        for key in best:
            name, row = self.rows[key]
            catalog[name].append(row.copy())
        return Selection(catalog)

    def reassess(self, open_revisions: list) -> list:
        """Consume lesson.approved and return linked events for affected open revisions."""
        trigger = self.cutoff
        if trigger.type != "lesson.approved" or len(open_revisions) > MAX_OPEN:
            raise ValueError("Expected one lesson approval and a bounded batch of open revisions")
        key = trigger.data.get("lesson_id")
        nonempty(key)
        if key not in self.rows or self.rows[key][1]["version"] != trigger.data.get("version"):
            raise Unavailable("Approval does not match an active lesson")
        collection, lesson = self.rows[key]
        results = {}
        for previous in open_revisions:
            if previous.tenant != trigger.tenant or previous.available > trigger.available:
                continue
            revision = replace(previous, occurred=trigger.occurred, available=trigger.available)
            selected = self.search(revision, key)
            old = previous.data.get("catalog", {})
            if not selected.catalog or lesson in old.get(collection, []):
                continue
            link = dict(previous=previous.id, approval=trigger.id, lesson_id=key)
            linked = replace(revision, id=digest([trigger.tenant, link]), data=dict(revision.data, lineage=link))
            results[linked.id] = self.spec.capture(linked, selected)
        return list(results.values())
