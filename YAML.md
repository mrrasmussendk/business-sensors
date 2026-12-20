# Business Sensors YAML v1

Copy [inactive.yaml](examples/sensors/inactive.yaml) for a deterministic check or
[retention.yaml](examples/sensors/retention.yaml) for selective judgment.
The first comment points YAML editors at the [JSON Schema](src/business_sensors/extensions/sensor.schema.json).
Run these commands from the repository root in a virtual environment.

```sh
python -m pip install '.[yaml]'
sensors validate examples/sensors
sensors run examples/sensors --database demo.db --records examples/answers.json < examples/events.jsonl
sensors replay examples/sensors/retention.yaml --records examples/answers.json < examples/events.jsonl
```

Validation and run accept a single file or a directory. Discovery reads top-level YAML files
and one level of `*/sensor.yaml` manifests. Names must be unique. Deeper fixture
files and unrelated nested YAML are ignored. Restart the worker to load changes.
Run skips events already committed to the same database. Replay scores one
file at a time using a fresh store, with no live model calls.

## Contract

A producer sends one JSON object per event. Here is a complete input for inactive.yaml.

```json
{"id":"u7","type":"usage.changed","tenant":"demo","entity":"A","occurred":10,"available":12,"data":{"drop_percent":100}}
```

The following finding is what a consumer receives for that input. Use finding_id for deduplication.

```json
{
  "at": 12,
  "entity": "A",
  "event": "u7",
  "finding_id": "78aeb69add527ed277c338e4f47e55cddd9d0bddfb3a432147c10a7ef8dd8de4",
  "issue": "inactive",
  "requests": [],
  "sensor": "adoption",
  "severity": 1,
  "status": "open",
  "summary": "Usage stopped entirely.",
  "tenant": "demo",
  "version": "1"
}
```

The CLI prints a diagnostic for every matching evaluation. Only open, escalate
and remind go to the broker's findings destination. Quiet means the rule did
not fire. Suppressed means the cooldown muted a repeat. Unknown means the
input, evidence, budget or judgment prevented a decision. Route diagnostics
to your monitoring system separately. Duplicate deliveries produce no evaluation.

| YAML key | Meaning |
| --- | --- |
| api, name, version | Use sensors/v1, a stable name and a quoted version string (default "1"). Bump the version when changing semantics. |
| input.event | One trigger type. Ingest history events through the same stream before the trigger. |
| input.fields | Required top-level data keys with integer, number, boolean or string types. Numeric min and max are inclusive. Extra event fields are ignored by checks. |
| when | Choose all or any over a nonempty list of field, op, value checks. Use eq or ne for every type, plus gt, gte, lt or lte for numbers. |
| judge.uncertain_labels | Optional list such as `[needs_review]`. Give each listed label a severity from 1 to 3. It emits a review with `uncertain: true` and earns no detection credit. Other positive severities retain their existing meaning. |
| judge.fields | Optional list of declared fields to send from the trigger. |
| judge.history | Optional named lists of prior scalar values from event.data, newest occurrence first. Each needs event, field, days and limit (1–100). Scope is the same tenant and entity at trigger availability. |
| judge.question, judge.result | The question and the key to read from the returned object. Supply fields, history or both. Missing history produces unknown before calling the judge. |
| output | Fixed issue and summary. For a deterministic rule, severity is 1–3. With a judge, map string labels to 0–3. Zero means quiet. Any unlisted label gives unknown. |
| daily_calls, cooldown_seconds | Defaults are 20 judgments per tenant per sensor per UTC day and 604800 seconds between same-severity findings. Higher severity escalates immediately. |

Quote YAML words such as "yes", "no", "on" and "off" when you intend strings.
Rules contain no imports, expressions, credentials or endpoints. Review rules before deployment.
They control which data reaches the model. Treat event content as untrusted and
configure timeouts, redaction and model access in the host.

## Use another framework

One synchronous adapter takes a callable accepting a single dictionary. The retention
example passes a question and evidence like `{"notes":["Please cancel."]}`.
The callable returns a dictionary like `{"risk":"critical"}` or JSON object text.
Select an adapter in Python and reuse the YAML unchanged.

```python
from business_sensors import Runtime, load_sensors
from business_sensors.adapters import adapter, langchain, haystack

def build_host(review):
    return Runtime(load_sensors("examples/sensors"), "sensors.db",
                   model=adapter(review), model_id="review-v1")

# Other options for Runtime(model=...)
# langchain(runnable)  accepts .invoke(payload) returning structured data
# haystack(pipeline, component="review", output="review", socket="result")
```

Use a structured runnable or wrap a raw chat message with an output parser.
A LangGraph graph can use the same invoke interface if it accepts those keys
and returns the result in its state. For other frameworks, wrap the SDK with
a function that converts this payload and extracts the decision. Exceptions
and malformed responses become unknown. Configure a model ID matching the
recordings for replay. This release shares one judge across a runtime.

Run [the framework example](examples/frameworks.py) with local test decisions.

```sh
python -m pip install '.[yaml]' 'langchain-core>=0.3,<2' 'haystack-ai>=2,<3'
python -m examples.frameworks
```

## Brokers

Use [the worker](examples/worker.py) with a configured broker and an isolated
database for each subscription set. For the demo stream use the supplied
recordings. A new request without a matching recording yields unknown.

```sh
python -m pip install '.[yaml,brokers]'
python -m examples.worker redis --rules examples/sensors --records examples/answers.json --database rules.db
```

Replace redis with kafka or rabbitmq using the [broker guide](BROKERS.md).
For a live judge, pass your configured Runtime to run_worker in Python or
use the CLI's explicit --live mode for a chat-completions endpoint. The worker
example uses the original adoption group. Stop the old worker before switching
and use a dedicated stream or group for independent deployments.
