import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .runtime import Runtime

HISTORY_DAYS = 30
HISTORY_LIMIT = 20

from .events import DAY, Event, digest, encode, nonempty
from .findings import Unavailable


class Context:
    def __init__(self, host: "Runtime", spec, event):
        self._host, self._spec, self._event = host, spec, event
        self.now = event.available
        self.requests = []
        self._scope = (spec.name, spec.version, event.tenant, event.entity)
        self._memory_key = encode(self._scope)
        self.memory = host._get("memory", self._memory_key, {})

    def history(self, topic, *, days=HISTORY_DAYS, limit=HISTORY_LIMIT):
        """Prior observations for this entity only, newest occurrence first."""
        if type(limit) is not int or limit < 1 or type(days) is not int or days < 0:
            raise ValueError("Invalid history window")
        e = self._event
        rows = self._host.db.execute(
            """SELECT body FROM events WHERE tenant=? AND entity=? AND topic=?
               AND available<=? AND occurred>=? AND id<>?
               ORDER BY occurred DESC, available DESC, rowid DESC LIMIT ?""",
            (e.tenant, e.entity, topic, self.now, self.now-days*DAY, e.id, limit))
        return [Event(**self._host.policy.unpack(row[0])) for row in rows]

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
            try:
                reply = h.model(question, h.policy.release(h.model, evidence))
            except Exception as exc:
                raise Unavailable("model invocation failed") from exc
        if not isinstance(reply, dict):
            raise Unavailable("expected a model response object")
        if h.policy.record_answers:
            h._put("answers", key, reply)
        return json.loads(encode(reply))
