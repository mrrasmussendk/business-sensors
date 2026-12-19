# Broker adapters • 0.2.0a1

The same Python sensor can run against Kafka, RabbitMQ, or Redis Streams. SDK imports are lazy. Install one extra or use `python -m pip install '.[brokers]'` for all three.

| Install | Run from this checkout | Connection setting |
|---|---|---|
| `pip install '.[kafka]'` | `python -m examples.worker kafka` | KAFKA_SERVERS |
| `pip install '.[rabbitmq]'` | `python -m examples.worker rabbitmq` | AMQP_URL |
| `pip install '.[redis]'` | `python -m examples.worker redis` | REDIS_URL |

The example expects a local test broker on its default port. It runs the deterministic adoption sensor. It stores state in a separate database per transport and uses sensor.events and sensor.findings. Start a worker and send an event from another terminal in the project directory, changing redis to the chosen broker.

```sh
python - <<'PY'
from business_sensors import Event
from examples.worker import connect
with connect("redis") as broker:
    broker.send(Event("usage-1", "usage.changed", "demo", "account-19",
                      1770000000, 1770000001, {"drop_percent":100}))
PY
```

Look for one open finding in the worker output and in sensor.findings. A second identical delivery yields no new finding. Use different IDs for distinct observations.

## Wire format and setup

An input is the same JSON Event used by the CLI. The output is a separate JSON finding record with finding_id, tenant, entity, event, sensor, version, status, issue, severity, summary, at and requests. Context-only events belong on the same input so the runtime can retain them. Do not send raw findings back into the input.

- Kafka uses UTF-8 JSON values. Provision both topics first. Use tenant as the event key and preserve per-tenant availability order. Output keys are finding IDs. Kafka.connect accepts shared connection settings via config. Offsets commit synchronously per record. Publishing uses idempotence, all-replica acknowledgments and a 30-second confirmation wait.
- RabbitMQ uses durable input and output queues on the default exchange, persistent JSON messages, mandatory routing, publisher confirms and manual delivery acknowledgments. Set the heartbeat above your maximum blocking work interval. Different applications sharing a queue compete for deliveries. Use separate queues and upstream routing when fan-out is needed.
- Redis Streams uses the payload field containing JSON bytes. A new group starts at 0-0. Restart with the same stable consumer name and local database. The worker reads its own pending entries before new ones. There is no automatic ownership transfer from abandoned consumers. Do not trim pending entries. XADD confirms server acceptance. Persistence depends on Redis configuration.

## Delivery and failure behavior

Use one worker, one consumer identity and one durable SQLite database per input subscription. Do not share a database among independent workers. Multiple sensors can be registered together in that one Runtime. A sensor added later needs its own replay to see old events. Scale-out and partition reassignments across separate state stores are outside this alpha.

The worker drains pending findings on startup. It commits input and outbox changes locally, publishes each pending finding, removes it only after confirmation, then acknowledges the input. Failure closes the consumer and propagates the exception. Restart with the same database. A crash after publish and before local acknowledgment can duplicate a finding. Deduplicate downstream by finding_id. This is at-least-once delivery under durable broker and state configuration. Model calls can also repeat before local commit.

Unknown assessments are completed evaluations and are acknowledged. The optional on_result callback is for diagnostics only. It is not a durable queue. Invalid JSON, conflicting IDs or backwards availability halt consumption. Investigate and quarantine offending records before resuming. No automatic dead-letter handling or retry loop is enabled. Choose broker timeouts above the worst-case evaluation and publish time. Use encrypted connections and supply secrets through runtime configuration.

## Run tests

`python -m unittest discover -s tests -v` runs offline tests. Set TEST_REDIS, TEST_AMQP or TEST_KAFKA to enable integrations on disposable instances. TEST_KAFKA=mock uses librdkafka's local mock cluster. Real Kafka tests expect topic auto-creation and leave uniquely named topics. The broker CI job configures disposable services for all three transports.
