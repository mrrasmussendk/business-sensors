# Business Sensors

A small Python framework for watching business events, investigating selectively, and publishing findings. Run the same sensor on a live stream or replay it offline. MIT licensed, Python 3.10+, no mandatory runtime dependencies.

**v0.2 alpha** adds optional [Kafka, RabbitMQ and Redis Streams adapters](BROKERS.md), an example worker and broker integration tests.

## What happens when your company buys new software?

Imagine a bank buys a PDF service to make internal reports. Months later a
mortgage team changes its portal. Customers can now receive an offer only if
that service produces a signed document. The supplier contract still says
"internal reporting". Who notices?

**D39** compares the uses that Risk approved with the uses that product teams
report. It opens a review when the bank may have become dependent on the service.
**D11** answers a different question. If payments fail twice for the same
reason, could the combined harm be serious even though each ticket was minor?

A sensor runs when it receives a business event, such as a changed software
inventory or a monthly review request. A finding is a message a team can act
on. You decide which team receives it and how to track the response.

| Start here | What you will see | Try it with Docker Compose v2 |
| --- | --- | --- |
| [D39 · Automatic investigations](packs/dora/SIGNALS.md) | Usage and operational changes trigger review while the inventory stays unchanged. | `docker compose -f compose.signals.yaml up --build --exit-code-from signals` |
| [D39 · Supplier criticality drift](packs/dora/D39.md) | One optional feature becomes essential, then Risk updates the assessment. | `docker compose -f compose.d39.yaml up --build --exit-code-from d39` |
| [D11 · Recurring incidents](packs/dora/D11.md) | Two payments outages affect 11 distinct clients and cost €106,000 together. | `docker compose -f compose.dora.yaml up --build --exit-code-from d11` |

Run any one command in the repository root. Each demo starts Redis, sends
fictional events, checks the output and exits. Look for PASS. The examples use
scripted judgments so anyone can reproduce the results without an AI account.
Each guide explains how to opt into a live model and clean up the containers.

### How does it know that more people use the PDF service?

The lending portal records who successfully generated an offer. A local job
counts each person once per week. [Run the PDF example](CONNECTORS.md) to
see two active users become five. A shared supplier API key alone cannot tell
you how many people used it. D39 can now investigate growth automatically alongside changes in departments,
applications, spend, customer exposure and fallback availability.
[Follow the full story](packs/dora/SIGNALS.md) from audit log to risk review.

### Connect your first system

1. **Agree on the business question.** Ask the software owner what stops if the
   service fails, who depends on it and whether a fallback has actually been tested.
2. **Choose the source of each fact.** Procurement identifies the agreement.
   Risk supplies the signed-off scope. The service catalogue supplies current
   dependencies. Incident managers and Finance supply incident impacts.
3. **Translate changes into events.** Begin with the [working CSV example](packs/dora/D39.md#try-a-software-inventory-export).
   Later a webhook or scheduled job can send the same JSON to your broker.
   The framework cannot discover software or read tickets without those feeds.
4. **Route findings to an owner.** Start in observation mode. Compare findings
   with human decisions before relying on them. Neither example changes a
   contract, closes a ticket or submits a regulatory report.

[Follow a rollout from purchase to incident review](packs/dora/README.md)
for team responsibilities, event contracts and deployment guidance.

## Add a sensor with YAML

Save a file like [inactive.yaml](examples/sensors/inactive.yaml) in your rules directory.

```yaml
api: sensors/v1
name: adoption
input:
  event: usage.changed
  fields:
    drop_percent: {type: integer, min: 0, max: 100}
when:
  all:
    - {field: drop_percent, op: eq, value: 100}
output:
  issue: inactive
  severity: 1
  summary: Usage stopped entirely.
```

```sh
python -m pip install '.[yaml]'
sensors validate examples/sensors
sensors replay examples/sensors/retention.yaml --records examples/answers.json < examples/events.jsonl
```

For a judgment after the deterministic checks, see [retention.yaml](examples/sensors/retention.yaml).
The [YAML guide](YAML.md) covers the input and output contracts, directory loading,
LangChain and Haystack examples, and custom framework adapters.

## Docker proof of concept

Run from the repository root with Docker Compose v2. The first run downloads images and Python dependencies.

```sh
docker compose up --build --exit-code-from poc
docker compose down -v
```

The demo starts Redis on an internal network and waits for a successful health check.
A producer writes synthetic tickets and usage changes to a Redis stream. The
[retention sensor](examples/sensors/retention.yaml) checks for a drop of at least 40%,
then reviews recent tickets using recorded judgments. No API key is needed.
A 45% drop opens a finding for A. The repeated warning is suppressed.
A late cancellation ticket becomes visible before the next drop and raises
the severity. B is on holiday and C stays below threshold.

The [demo](examples/poc.py) reads the output stream, checks the decisions
and acknowledgments, then deletes its two temporary streams. Expect exit code
zero and this final line from the poc container.

```text
PASS: 9 deliveries, 5 evaluations, 2 published findings, 0 pending.
```

This one-shot demo uses in-memory SQLite. For a long-running worker with
persistent state, see [broker setup](BROKERS.md).

## Offline first run

From the extracted project directory, run the bundled synthetic case.

```sh
python demo.py
python -m unittest discover -s tests -v
```

Customer A triggers a warning, a repeat is suppressed, and a cancellation escalates it. A planned closure explains B's decline. C stays below threshold. D churns without generating an event. Measuring against all four eligible accounts reveals one detected churn out of two. The four recorded responses are illustrative fixtures. The demo makes zero model requests over the network.

## Write a sensor

Save this program as watch.py in the project directory.

```python
from business_sensors import Finding, sensor

@sensor("account-health", "usage.changed", cooldown=7 * 86400)
def watch(event, ctx):
    if event.data["drop_percent"] < 40:
        return
    notes = ctx.history("ticket.opened", days=30)
    if notes:
        return Finding("usage-risk", 2, f"Check account {event.entity}")
```

Run it with the supplied event stream. Redirect any newline-delimited event source into the same command for ongoing operation.

```sh
python -m business_sensors run watch:watch --database watch.db < examples/events.jsonl
```

Each input line is a JSON object with id, type, tenant, entity, occurred, available and data. Both timestamps are integer Unix seconds in UTC. Occurrence is when the fact happened. Availability is when the sensor first had access. Use stable IDs unique across producers within a tenant. Preserve the original timestamps on redelivery.

The CLI prints a diagnostic record for each matching evaluation. Forward only open, escalate and remind as findings. On re-running an identical stream against the same database, nothing prints because every event has already been processed. Use a fresh database for a new stream or changed subscription set.

## Add selective intelligence

See examples/retention.py. A program may read previous evidence, update JSON memory, request a structured assessment and return one finding or None. Raise Unavailable when a necessary fact cannot be established. A model receives only the question and explicitly selected evidence. Validate its fields and keep control of publication in your code.

Replay with saved answers and no live model.

```sh
python -m business_sensors replay examples.retention:retention --records examples/answers.json --population examples/population.json < examples/events.jsonl
```

For opt-in live use, set SENSOR_ENDPOINT to the full chat completions URL of your trusted provider and SENSOR_TOKEN if required. HTTPS is required except on loopback. The endpoint must accept a messages array and return a JSON object encoded in choices[0].message.content. Use synthetic data for your first run.

```sh
python -m business_sensors run examples.retention:retention --database live.db --live --model-id YOUR_MODEL < examples/events.jsonl
```

The Python API accepts any synchronous model callable taking (question, evidence) and returning a dictionary. Use a stable model revision as model_id. Save host.recordings() as JSON to reuse it offline with the same model_id. Keys include the sensor version, tenant, entity, event ID, observation time, call position, question and selected evidence. If a changed request has no answer it produces unknown. A failed model call consumes an investigation slot and produces an unknown result. The host does not silently retry.

## Integrate a broker

```python
from business_sensors import Runtime
from examples.retention import retention, adoption

def process(events, model, publish):
    with Runtime([retention, adoption], "state.db",
                 model=model, model_id="retention-model-v1") as host:
        def drain():
            for finding in host.pending():
                publish(finding)  # return only after durable acceptance
                host.acknowledge(finding["finding_id"])
        drain()
        for event in events:
            results = host.ingest(event)
            # Record unknown evaluations for follow-up before acknowledging input.
            print(results)
            drain()
```

Your integration supplies Event objects and a publisher. Persist an inbound acknowledgment only after the SQLite commit. Deduplicate deliveries by finding_id downstream. A crash after publication but before acknowledgment can cause redelivery. The CLI intentionally leaves the outbox for an independent consumer.

## Semantics

- All input events become history. Only subscribed types run a sensor. Prior events outside the topic are still queryable. History is scoped to tenant and entity, excludes the current input and filters by occurrence within the lookback window. Submit incremental facts as immutable events. Resolve corrections in application logic.
- Replay uses a fresh in-memory store, ordered by availability, preserving input order for ties. Live ingestion rejects backwards availability within a tenant. Memory is per sensor version, tenant and entity. Cooldown keys use sensor name, tenant, entity and issue. A higher severity can escalate immediately. Equal or lower severity may remind once cooldown expires.
- The daily limit counts accepted investigation attempts per sensor name and tenant per UTC day. It does not bound tokens or currency. There is no model call unless the sensor explicitly requests one and a model is configured.
- The optional population maps each eligible tenant and entity to a known outcome in one scoring window. Precision and recall count distinct entities with at least one emitted finding. Triggered means a subscription matched, even if a later check stayed quiet. One unknown withholds both scores because later suppression or budgets may also change. Do not mix observation times with later outcomes. Choose the cutoff before scoring and keep outcome labels out of the input stream.
- Backtests measure detection. They cannot establish whether an intervention caused a business outcome. Missing historical data, event completeness and the accuracy of supplied labels remain the caller's responsibility.

## Scope of this release

Use trusted Python programs. Offline mode disables framework model calls and provides no external publisher. It is not a security sandbox for arbitrary code. Database files and recordings can contain sensitive plaintext. Restrict access, redact evidence, and set retention outside this starter. Do not commit credentials or production traces.

This single-writer implementation runs the model inside the event transaction. A crash can repeat a call made before commit. Unknown results commit the input but discard changes to sensor memory. Use a new observation to retry. No distributed state management, automatic history deletion or hosted control plane is included.

## Install

The source runs directly. To install into a virtual environment use `python -m pip install .`. The wheel includes the library and the sensors command. Examples remain in this source directory. Use an importable module for installed programs.

Contributions are welcome. Read CONTRIBUTING.md and LICENSE.
