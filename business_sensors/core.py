"""A single-writer SQLite host for synchronous, trusted sensor programs."""
from dataclasses import asdict, dataclass
import hashlib
import json
import sqlite3
from typing import Callable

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


@dataclass(frozen=True)
class Finding:
    issue: str
    severity: int
    summary: str

    def __post_init__(self):
        nonempty(self.issue, self.summary)
        if type(self.severity) is not int or self.severity not in (1, 2, 3):
            raise ValueError("Severity must be 1, 2 or 3")


@dataclass(frozen=True)
class Sensor:
    name: str
    version: str
    topics: tuple
    cooldown: int
    daily_calls: int
    observe: Callable


def sensor(name, *topics, version="1", cooldown=7 * DAY, daily_calls=20):
    nonempty(name, version, *topics)
    if not topics or any(type(n) is not int or n < 0 for n in (cooldown, daily_calls)):
        raise ValueError("Supply topics and nonnegative integer limits")
    return lambda fn: Sensor(name, version, topics, cooldown, daily_calls, fn)


class Unavailable(Exception):
    """Raise when the sensor lacks evidence. The result remains unknown."""


class Context:
    def __init__(self, host, spec, event):
        self._host, self._spec, self._event = host, spec, event
        self.now = event.available
        self.requests = []
        self._scope = (spec.name, spec.version, event.tenant, event.entity)
        self._memory_key = encode(self._scope)
        self.memory = host._get("memory", self._memory_key, {})

    def history(self, topic, *, days=30, limit=20):
        """Prior observations for this entity only, newest occurrence first."""
        if type(limit) is not int or limit < 1 or type(days) is not int or days < 0:
            raise ValueError("Invalid history window")
        e = self._event
        rows = self._host.db.execute(
            """SELECT body FROM events WHERE tenant=? AND entity=? AND topic=?
               AND available<=? AND occurred>=? AND id<>?
               ORDER BY occurred DESC, available DESC, rowid DESC LIMIT ?""",
            (e.tenant, e.entity, topic, self.now, self.now-days*DAY, e.id, limit))
        return [Event(**json.loads(row[0])) for row in rows]

    def investigate(self, question, evidence):
        """Only explicit evidence is passed to the configured model."""
        nonempty(question)
        h = self._host
        key = digest([self._scope, self._event.id, self.now, h.model_id,
                      len(self.requests), question, evidence])
        quota = encode([self._spec.name, self._event.tenant, self.now // DAY])
        used = h._get("calls", quota, 0)
        if used >= self._spec.daily_calls:
            raise Unavailable("daily investigation limit")
        h._put("calls", quota, used+1)
        self.requests.append(key)
        if h.model is None:
            if key not in h.records:
                raise Unavailable("no recorded answer")
            reply = h.records[key]
        else:
            reply = h.model(question, json.loads(encode(evidence)))
        if not isinstance(reply, dict):
            raise Unavailable("expected a model response object")
        h._put("answers", key, reply)
        return json.loads(encode(reply))


class Runtime:
    def __init__(self, sensors, path=":memory:", *, model=None, model_id="fixture-v1",
                 records=None):
        self.sensors = tuple(sensors)
        if len({s.name for s in self.sensors}) != len(self.sensors):
            raise ValueError("Duplicate sensor name")
        nonempty(model_id)
        self.model, self.model_id, self.records = model, model_id, records or {}
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS events(
          tenant TEXT, id TEXT, entity TEXT, topic TEXT, occurred INTEGER,
          available INTEGER, body TEXT, PRIMARY KEY(tenant,id));
        CREATE INDEX IF NOT EXISTS history ON events(tenant,entity,topic,occurred);
        CREATE TABLE IF NOT EXISTS kv(bucket TEXT,k TEXT,v TEXT,PRIMARY KEY(bucket,k));
        CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,body TEXT);
        """)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.db.close()

    def _get(self, bucket, key, default=None):
        row = self.db.execute("SELECT v FROM kv WHERE bucket=? AND k=?", (bucket, key)).fetchone()
        return json.loads(row[0]) if row else default

    def _put(self, bucket, key, value):
        self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?,?)", (bucket,key,encode(value)))

    def recordings(self):
        return {k: json.loads(v) for k,v in self.db.execute("SELECT k,v FROM kv WHERE bucket='answers'")}

    def pending(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT body FROM outbox ORDER BY rowid")]

    def acknowledge(self, finding_id):
        with self.db:
            self.db.execute("DELETE FROM outbox WHERE id=?", (finding_id,))

    def ingest(self, event):
        e = event
        body = encode(asdict(e))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            prior = self.db.execute("SELECT body FROM events WHERE tenant=? AND id=?",
                                    (e.tenant,e.id)).fetchone()
            if prior:
                if body != prior[0]:
                    raise ValueError("Event ID reused with different content")
                return []
            if e.available < self._get("clock", e.tenant, 0):
                raise ValueError("Ingest in availability order within a tenant")
            self._put("clock", e.tenant, e.available)
            self.db.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?)",
                            (e.tenant,e.id,e.entity,e.type,e.occurred,e.available,body))
            return [self._run(s, Event(**json.loads(body))) for s in self.sensors
                    if e.type in s.topics]

    def _run(self, s, e):
        ctx = Context(self, s, e)
        result = dict(sensor=s.name, version=s.version, event=e.id, tenant=e.tenant,
                      entity=e.entity, at=e.available, requests=ctx.requests)
        try:
            finding = s.observe(e, ctx)
        except Unavailable as exc:
            return dict(result, status="unknown", reason=str(exc))
        self._put("memory", ctx._memory_key, ctx.memory)
        if finding is None:
            return dict(result, status="quiet")
        if not isinstance(finding, Finding):
            raise TypeError("Sensor must return a Finding or None")
        key = encode([s.name, e.tenant, e.entity, finding.issue])
        last = self._get("alerts", key)
        status = "open"
        if last:
            if finding.severity > last["severity"]:
                status = "escalate"
            elif ctx.now-last["at"] < s.cooldown:
                return dict(result, status="suppressed")
            else:
                status = "remind"
        fid = digest([key, e.id, s.version])
        message = dict(result, status=status, finding_id=fid, **asdict(finding))
        self._put("alerts", key, {"at":ctx.now, "severity":finding.severity})
        self.db.execute("INSERT INTO outbox VALUES(?,?)", (fid,encode(message)))
        return message
