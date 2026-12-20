"""Single-writer SQLite host for synchronous, trusted sensor programs."""
from dataclasses import asdict
import json
import sqlite3

from .context import Context
from .events import Event, digest, encode, nonempty
from .findings import Finding, Unavailable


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
        CREATE TABLE IF NOT EXISTS review_outbox(
          id TEXT PRIMARY KEY,body TEXT,delivered INTEGER DEFAULT 0,retried INTEGER DEFAULT 0);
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

    def pending_reviews(self):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT body FROM review_outbox WHERE delivered=0 ORDER BY rowid")]

    def retry(self, review_id, available):
        """Reassess just the failed sensor with current knowledge at a new cutoff."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT body FROM review_outbox WHERE id=? AND retried=0",
                                  (review_id,)).fetchone()
            if not row:
                raise ValueError("Missing or previously retried review")
            review = json.loads(row[0])
            spec = next((s for s in self.sensors if (s.name, s.version) ==
                         (review["sensor"], review["version"])), None)
            if spec is None:
                raise ValueError("Original sensor version required")
            tenant = review["tenant"]
            if available < self._get("clock", tenant, 0):
                raise ValueError("Retry must use current knowledge")
            body, = self.db.execute("SELECT body FROM events WHERE tenant=? AND id=?",
                                    (tenant, review["original"])).fetchone()
            event = Event(**dict(json.loads(body), id=digest(["retry", review_id]), available=available))
            self._put("clock", tenant, available)
            self.db.execute("UPDATE review_outbox SET retried=1 WHERE id=?", (review_id,))
            return self._run(spec, event, review["original"])

    def acknowledge(self, finding_id):
        with self.db:
            self.db.execute("UPDATE review_outbox SET delivered=1 WHERE id=?", (finding_id,))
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

    def _run(self, s, e, original=None):
        ctx = Context(self, s, e)
        result = dict(sensor=s.name, version=s.version, event=e.id, tenant=e.tenant,
                      entity=e.entity, at=e.available, requests=ctx.requests)
        if original is not None:
            result["original"] = original
        try:
            finding = s.observe(e, ctx)
        except Unavailable as exc:
            token = digest(["unknown", s.name, s.version, e.tenant, e.id])
            review = dict(result, status="unknown", reason=str(exc), finding_id=token,
                          uncertain=True, original=original or e.id)
            self.db.execute("INSERT INTO review_outbox(id,body) VALUES(?,?)", (token, encode(review)))
            return review
        return self._record(ctx, result, finding)

    def _record(self, ctx: Context, result, finding):
        s, e = ctx._spec, ctx._event
        self._put("memory", ctx._memory_key, ctx.memory)
        if finding is None:
            return dict(result, status="quiet")
        if not isinstance(finding, Finding):
            raise TypeError("Sensor must return a Finding or None")
        key = encode([s.name, e.tenant, e.entity, finding.issue])
        last = self._get("alerts", key)
        status = "open"
        if last:
            resolved = last.get("uncertain") and not finding.uncertain
            if resolved or finding.severity > last["severity"]:
                status = "escalate"
            elif ctx.now-last["at"] < s.cooldown:
                return dict(result, status="suppressed", uncertain=finding.uncertain)
            else:
                status = "remind"
        fid = digest([key, e.id, s.version])
        message = dict(result, status=status, finding_id=fid, **asdict(finding))
        self._put("alerts", key, {"at":ctx.now, "severity":finding.severity, "uncertain":finding.uncertain})
        self.db.execute("INSERT INTO outbox VALUES(?,?)", (fid,encode(message)))
        return message
