"""Round-trip a demo batch through isolated Redis streams."""
import json
from uuid import uuid4

from business_sensors import Runtime
from business_sensors.brokers import RedisStreams, run_worker


def via_redis(rows, host: Runtime, url, group):
    import redis
    prefix = group + ":" + uuid4().hex
    source, target = prefix + ":input", prefix + ":findings"

    def connect():
        return RedisStreams.connect(url, source, target, group=group, consumer="demo")

    trace = []
    with redis.Redis.from_url(url) as client:
        try:
            with connect() as writer:
                for row in rows:
                    writer.send(row)
            count = run_worker(host, connect(), limit=len(rows), stop_when_idle=True,
                               on_result=trace.append)
            findings = [json.loads(v[b"payload"]) for _, v in client.xrange(target)]
            if (count != len(rows) or host.pending() or client.xpending(source, group)["pending"]
                    or findings != [r for r in trace if "finding_id" in r]):
                raise RuntimeError("Incomplete Redis delivery")
        finally:
            client.delete(source, target)
    return trace
