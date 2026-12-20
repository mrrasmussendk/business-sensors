# Business Sensors

A business sensor watches events, checks a rule and raises a finding when
someone needs to act. A sensor can ask a model to interpret evidence. A plain
threshold works without an LLM, broker or knowledge server.

## What belongs where?

| Layer | Responsibility | Start here |
|---|---|---|
| Framework | Event handling, state, budgets, replay, CLI and broker adapters | [src/business_sensors](src/business_sensors/) |
| Sensor packs | Domain rules, schemas and judgment prompts | [DORA](packs/dora/) |
| Knowledge provider | Read documents for sensors that need them | [OpenLore](packs/openlore/) |
| Temporal facts | Resolve a cited value using its effective date and the decision cutoff | [Orlog or your own database](examples/temporal/README.md) |
| Claim verification | Check a reporting agent's structured claim against its cited record | [Optional Orlog verifier](examples/claims/README.md) |
| PostgreSQL evidence | Check whether a recovery report is missing a failed drill and replay the decision offline | [v0.9 Docker walkthrough](examples/evidence/README.md) |
| Examples | Sample integrations, Docker scenarios and synthetic data | [Example guide](examples/README.md) |

The framework accepts an **event** and runs the sensors subscribed to its type.
Your sensor decides which evidence matters. The result is a **finding**, a
quiet evaluation or an unknown outcome. Your integration decides where a
finding goes.

## Did Payments really pass its recovery test?

Payments failed in May. An agent's June draft says it passed and cites a real
test from Cards. v0.8 raises two independent findings. Operations gets the
failed drill. The report owner gets the misleading citation. If Orlog is
unavailable, Operations still gets the failure and the report owner gets
an uncertain review.

```sh
docker compose -f compose.claims.yaml run --build --rm claims
```

[Run the four drafts, simulate an outage and see both sequences](examples/claims/README.md).

## Why did D39 flag the PDF supplier in May?

The mortgage team classifies its PDF workflow as critical. In May the approved
register still says standard. In June someone corrects the register back to
April. A lookup of today's row would hide the gap the sensor saw in May.

```sh
docker compose -f compose.temporal.yaml run --build --rm temporal
```

The v0.7 demo uses real Orlog in a disposable workspace. It keeps both records,
then replays the May finding and the quiet June reassessment offline.
[See the sequence diagrams and database comparison](examples/temporal/README.md).

## Did the sensor actually detect a risk?

Try this from a checkout after installing the YAML bundle below.

```sh
sensors backtest dora/discovery --cutoff 1770000001 \
  --population examples/discovery_population.json --against dora/discovery \
  --against-model-id missing-recordings --cost-per-call-micros 1000
```

The same risky payment change reaches a reviewer twice across two independent runs.
With recorded evidence the sensor detects the gap. Without the answer it asks
for help and scores zero detections. [Read the scores, install separate packs
and replay a new lesson](docs/evaluation.md).

## Build your first sensor

From a checkout with Python 3.10+ and a fresh virtual environment, run

```sh
python -m pip install '.[yaml]'
sensors new customer_churn
sensors validate customer_churn
sensors simulate customer_churn
sensors backtest customer_churn
sensors run customer_churn --database churn.db < customer_churn/fixtures/events.jsonl
```

The generated sensor sees a 5% drop in usage, then a 65% drop. It opens one
finding. Change the threshold in `customer_churn/sensor.yaml` and simulate
again. Simulation and backtesting use a fresh database and stay offline.

**Building your own application?** Start with [YAML](YAML.md) or
[Python](#write-a-sensor). Then [connect a data source](CONNECTORS.md) and
[choose a broker](BROKERS.md).

**Exploring examples?** Try [customer retention](examples/README.md#docker-proof-of-concept-for-customer-retention),
[incident lesson discovery](examples/README.md#dynamic-discovery) or
[a separately packaged extension](examples/custom_sensor/README.md).

The wheel bundles the framework, OpenLore adapter and six DORA sensors with
offline fixtures. The CLI discovers installed extensions through entry points.
The framework source imports no example or DORA modules. The Docker scenarios
that depend on checkout files run from the repository root.

[Upgrade from v0.2](docs/migration.md) · [Contribute](CONTRIBUTING.md)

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

def process(events, sensors, model, publish):
    with Runtime(sensors, "state.db",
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

Your integration supplies sensor definitions, Event objects and a publisher. Persist an inbound acknowledgment only after the SQLite commit. Deduplicate deliveries by finding_id downstream. A crash after publication but before acknowledgment can cause redelivery. The CLI intentionally leaves the outbox for an independent consumer.

## Semantics

- All input events become history. Only subscribed types run a sensor. Prior events outside the topic are still queryable. History is scoped to tenant and entity, excludes the current input and filters by occurrence within the lookback window. Submit incremental facts as immutable events. Resolve corrections in application logic.
- Replay uses a fresh in-memory store, ordered by availability, preserving input order for ties. Live ingestion rejects backwards availability within a tenant. Memory is per sensor version, tenant and entity. Cooldown keys use sensor name, tenant, entity and issue. A higher severity can escalate immediately. Equal or lower severity may remind once cooldown expires.
- The daily limit counts accepted investigation attempts per sensor name and tenant per UTC day. It does not bound tokens or currency. There is no model call unless the sensor explicitly requests one and a model is configured.
- Precision and recall use distinct tenant/entity pairs with known outcomes. An uncertain review adds workload and earns no detection credit. An unhandled unknown withholds both scores. Include eligible entities that never triggered and keep outcome labels separate from the event stream.
- Backtests measure detection. They cannot establish whether an intervention caused a business outcome. Missing historical data, event completeness and the accuracy of supplied labels remain the caller's responsibility.

## Scope of this release

Use trusted Python programs. Offline mode disables framework model calls and provides no external publisher. It is not a security sandbox for arbitrary code. Database files and recordings can contain sensitive plaintext. Restrict access, redact evidence, and set retention outside this starter. Do not commit credentials or production traces.

Run one Runtime per worker. Inference happens before the SQLite write
transaction. The host checks a tenant revision at commit and discards stale
work if another writer advanced that tenant. Preserve per-tenant ordering and
redeliver on conflict. Calls can repeat after conflict or crash. Daily budgets
count committed attempts. A synchronous worker still waits for its own model.

## Unknown reviews and retries

When evidence is missing or a model fails, the runtime commits an uncertain
review with the event. Broker workers publish it on the findings destination
with `status: unknown` and acknowledge only after confirmation.
Use `host.pending_reviews()` for undelivered reviews. `host.pending()` still
returns findings, so an outage cannot increase detection counts.

Save the review's `finding_id`. After recovery call
`host.retry(review_id, available)` with a current UTC epoch second at or after
the tenant clock. This runs only the original sensor version, using current
memory, history and budget. Acknowledging delivery does not consume this
retry. A second failure creates another review ID linked to the original
event. Duplicate ingestion remains a no-op. Retry is a fresh assessment.
For malformed data, repair the upstream history before reassessing.

## Evidence keys

Configure `BUSINESS_SENSORS_HMAC_KEY` with 32 random bytes encoded as 64 hex
digits from a secret manager. Keep capture and verification inside one
trusted service. Any holder of this symmetric key can also sign. Without
configuration, a random process key supports short-lived demos only. Another
process or restart cannot validate those captures. Preserve the matching key
for historical replay. Legacy unsigned captures must be recaptured from a
trusted source. Never deploy the public keys in fixture commands.

## v0.10 protected deployment

Install `python -m pip install '.[privacy,yaml]'`. Supply a separate Fernet
key from a secret manager. Keep it independent of the evidence HMAC key.
Use a fresh database. Existing plaintext files require separate migration.

```python
import os
from business_sensors import ChatModel, Runtime, load_sensor
from business_sensors.core.privacy import DataPolicy

# Disable all external model requests until a release policy is approved.
policy = DataPolicy.protected(os.environ["SENSOR_STORAGE_KEY"].encode())
with Runtime([load_sensor("examples/claims/drill.yaml")], "protected.db", policy=policy) as host:
    print(len(host.pending_reviews()))
```

For an approved endpoint, supply both an exact URL and a function that
returns only permitted evidence. For example, a count-only sensor can use
`redact=lambda data: {"count": len(data["messages"])}`. A sensor that needs
the original text should stay disabled until a suitable release policy exists.
The check covers evidence passed to the configured model. Keep prompts static
and treat custom adapters as trusted code. A missing approval or redactor
produces an unknown review when the sensor requests inference.

| Data | Protected mode |
|---|---|
| Event bodies, sensor state, findings and reviews | Encrypted before SQLite writes |
| Model responses | Recording disabled. Sensor-derived findings can still include model output |
| IDs, topics, tenant, timestamps and lookup keys | Visible. Use opaque identifiers |
| Broker messages, external ledgers and logs | Govern separately |

The default remains compatible with existing plaintext workspaces. Define
access, retention and deletion procedures for databases, backups, logs and
broker destinations. Endpoint approval and supplier review belong to the
deploying organisation. Encryption alone does not establish compliance.

## Support scope

The primary path is the Python runtime with SQLite and YAML. Broker and
framework adapters are optional integrations. Packs own their own rules and
fixtures. Keep new domain logic in packs and test behavioural changes against
the primary path before expanding the adapter matrix.
