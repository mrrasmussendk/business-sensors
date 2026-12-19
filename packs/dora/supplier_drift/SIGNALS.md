# What if nobody updates the supplier inventory?

The register says the PDF service is an optional tool for staff. The lending
portal now uses it with customers. D39 can investigate that difference as soon
as evidence arrives, even if the register has stayed exactly the same.

## Run the story

From the repository root with Docker Compose v2:

```sh
docker compose up --build --exit-code-from signals signals
docker compose --profile dora down -v
```

The example starts Redis, reads a local [audit export](../../../examples/connectors/pdf.csv),
counts distinct users, sends eight events, checks the findings stream and exits.
The two starting records come from the [supplier story](fixtures/events.jsonl).
For this alternative scenario, the catalogue stays at MAP-2 throughout.

| Observation | What the example does |
| --- | --- |
| Risk approved internal reports. The catalogue also lists optional mortgage previews. | The scripted judge considers the preview routine. |
| Two weekly users become five. | D39 asks whether wider adoption changes the dependency. The preview still has a fallback, so the result stays quiet. |
| One department becomes three, one application becomes two, and comparable spend rises from €150 to €850. | Each change triggers a fresh assessment with the earlier observations. These facts alone do not prove that work would stop. |
| The portal starts exposing the workflow to customers. | PORTAL-1 opens a review. The customer exposure conflicts with the staff-only description. |
| An exercise shows the alternative is no longer available. | BCP-1 sends a follow-up even if the judge says routine. The original catalogue entry is still untouched. |

Look for one open and one remind. The two messages concern the same agreement.
Open a case with the lending owner, verify that an offer can be issued during an
outage, then correct the catalogue and obtain a fresh assessment where needed.
The sensor does not approve any change or classify the supplier.

## Bring evidence from your own systems

Start with one supplier agreement and one workflow. Agree on a stable key
such as DocCloud:agreement-42:pdf and a function ID such as mortgage-offers.
Publish the signed assessment and current inventory first, following the
[D39 onboarding guide](README.md). Then add the feeds you can verify.

| Feed | Measurement | Example trigger in [d39.yaml](sensor.yaml) |
| --- | --- | --- |
| Portal audit log | Distinct human users who successfully generated a PDF in each of two complete weeks | At least 5 current users and an increase of at least 3 |
| Directory joined to successful use | Distinct participating departments | Increase of at least 1 |
| API gateway or service catalogue | Distinct calling applications | Increase of at least 1 |
| Finance allocation | Comparable workflow spend in the same currency and period, in cents | Increase of at least 50,000 cents |
| Product release register | Is the workflow customer-facing? | false to true |
| Continuity exercise | Is a working fallback available? | true to false |

Each trigger works independently. A failed fallback can trigger review with
zero user observations. These are sample internal settings. A new department
replacing another at the same total count is invisible to a count-based rule.
Never attribute an entire agreement invoice to one workflow unless the
allocation supports it.

### 1. Count people at the source

Install the YAML extra from the repository root with
`python -m pip install '.[yaml]'`. Try the supplied data.

```sh
python -m examples.usage_export examples/connectors/pdf.yaml \
  --agreement DocCloud:agreement-42:pdf --workflow mortgage-offers \
  --end 1776038400 --as-of 1776038460 --complete \
  < examples/connectors/pdf.csv
```

The command writes a single pdf.usage-compared event to stdout. Its data has
workflow, previous_users, current_users and net_new. Forward this event to the
same input stream as the assessment and catalogue. Do not send individual
attempts. For your own data, copy the mapping, set the tenant and map the
columns. Use a scheduler to run the export after both weeks are complete.
The end is exclusive and as-of is the source availability cutoff. Keep both
stable on retry. An empty scope fails instead of assuming nobody used the tool.

[How to count users](../../../CONNECTORS.md) covers shared API keys, background
jobs and coverage checks. This job is not installed automatically.

### 2. Add other observations

For each source update, send a supplier.signal event like this one. The
[example feed](fixtures/signals.jsonl) shows every supported metric. Send decreases
and recovery events too, so that later reviews see the most recent state.

```json
{
  "id": "BCP-1",
  "type": "supplier.signal",
  "tenant": "demo-bank",
  "entity": "DocCloud:agreement-42:pdf",
  "occurred": 1776470400,
  "available": 1776470460,
  "data": {
    "workflow": "mortgage-offers",
    "metric": "fallback_available",
    "before": true,
    "after": false
  }
}
```

Use nonnegative integers for departments, applications and spend_cents.
Use JSON booleans for customer_facing and fallback_available. Emit stable
unique event IDs with UTC epoch seconds. Send events in availability order.
The demo supplies synthetic events. Connect your own sources with the
[YAML connectors](../../../CONNECTORS.md) or an integration you control.

### 3. Understand the review

The standard [worker](../README.md) runs D39 for all four configured event types.
Use its persistent database so a restart retains the latest signed assessment,
the current inventory and recent observations. For an existing installation,
deploy the updated package and YAML together. Previously consumed events are
not reprocessed automatically. Use a new database for a historical replay.

The sensor keeps the latest value of each metric for 30 days by occurrence
within the same tenant, agreement and workflow. Smaller changes update context
without spending a model call. Missing metrics remain absent. Older observations
cannot overwrite newer ones. Conflicting same-time readings, malformed counts
and expired incoming observations yield unknown. Monitor those diagnostics
and feed freshness independently. The stored assessment and catalogue persist
until superseded. Authoritative changes must still come from their owners.

Only the matching function descriptions and classifications, workflow ID,
metric values, timestamps and trigger go to the judge. Review findings cite the
assessment, inventory and metric event IDs. Missing scope, an unmapped workflow,
an unapproved critical dependency or a lost fallback requires human review
even when the judge disagrees. A missing or malformed model answer otherwise
prompts an uncertain review. Repeated signals can generate reminders. Deduplicate
delivery by finding_id and group cases by tenant, agreement, issue and workflow.
A quiet result does not close a case.

## Replay or switch to live inference

The default answers are [scripted fixtures](fixtures/signal-answers.json). Reproduce the
decisions without Redis or a model:

```sh
python -m packs.dora.supplier_drift.supplier_context | python -m business_sensors replay \
  packs/dora/supplier_drift/sensor.yaml --records packs/dora/supplier_drift/fixtures/signal-answers.json
```

For live inference set SENSOR_ENDPOINT to a trusted HTTPS chat-completions
endpoint and export SENSOR_MODEL and optionally SENSOR_TOKEN. Use synthetic
data first. The live judge can reach different conclusions.

```sh
docker compose run --build --rm \
  -e SENSOR_ENDPOINT -e SENSOR_MODEL -e SENSOR_TOKEN \
  signals python -u -B -m packs.dora.supplier_drift.demo --signals --live
docker compose --profile dora down -v
```
