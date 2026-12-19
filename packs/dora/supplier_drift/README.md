# D39 · When a supplier becomes essential

**Can the bank still issue mortgage offers if its PDF service goes down?**

In January the answer is yes. By April the answer is no. The software name
and contract have stayed the same. What changed is the work that depends on
it. This sensor compares what Risk approved with what business teams say
they need today. A finding asks someone to check that difference.

## How would we see more users?

Count successful actions by distinct users in a portal or audit export.
[Follow the automatic investigation](SIGNALS.md) to feed those counts directly
to D39 and combine them with department, application, spend, customer exposure
and fallback changes. The example below covers the original inventory-only flow.
Omit the optional signals section from your YAML to keep just that flow.

## See the story in Docker

From the repository root with Docker Compose v2, run

```sh
docker compose up --build --exit-code-from d39 d39
docker compose --profile dora down -v
```

The demo sends [seven events](fixtures/events.jsonl) through Redis Streams.
It uses [scripted answers](fixtures/answers.json) so that an API key is optional.
Watch for two messages in the findings stream, then a PASS line. The first
message opens a review. The second increases its priority.

| Event | What changed | Why the sensor reacts |
| --- | --- | --- |
| RISK-1 | Risk approves internal PDF reports. | Stores the approved scope. |
| MAP-1 | The catalogue shows internal reports only. | Exact match. No model call. |
| MAP-2 | Lending adds optional PDF previews. Staff can still issue offers. | The simulated judge considers this routine. |
| MAP-3 | The customer portal now requires a signed PDF for every offer. There is no fallback. | The judge sees a dependency that could stop lending. A priority 2 review opens. |
| MAP-4 | The owner marks mortgage offers as a critical or important function. The approval still covers reports only. | A fixed rule escalates the review to priority 3 even if the judge disagrees. |
| RISK-2 | Risk completes its review and approves the expanded scope. | Approved and observed use match. No new alert. |
| MAP-5 | The next catalogue export shows the same use. | No change. No model call. |

A quiet result means no new finding. The reviewer must still document and
close the original case. For example, the reviewer could verify the missing
fallback with Lending, check the contract with Procurement and assign a
recovery exercise to the service owner before signing off.

## Try a software inventory export

Start with two independent CSVs. [approved.csv](fixtures/approved.csv) is the
signed-off scope. [inventory.csv](fixtures/inventory.csv) is the catalogue after the
mortgage team changes its workflow. Each file represents **all** the functions
for one agreement and service at one point in time.

| Column | Who supplies it | Example |
| --- | --- | --- |
| id | The service catalogue assigns a stable function key. | mortgage-offers |
| classification | The business owner and Risk supply the function classification. | standard, critical_or_important or unknown |
| use | The product owner describes what fails, who is affected and whether another route works. | Every offer requires a signed PDF. There is no fallback. |

In a Python virtual environment, run these Bash commands from the project root.
The [converter](supplier_csv.py) reads each file and writes one
event. The example uses a temporary directory, so reruns start fresh.

```sh
python -m pip install '.[yaml]'
work=$(mktemp -d)
python -m packs.dora.supplier_drift.supplier_csv --complete --approved \
  --tenant demo-bank --entity DocCloud:agreement-42:pdf \
  --revision 1 --event-id RISK-1 --occurred 1767225600 --available 1767225660 \
  < packs/dora/supplier_drift/fixtures/approved.csv > "$work/events.jsonl"
python -m packs.dora.supplier_drift.supplier_csv --complete \
  --tenant demo-bank --entity DocCloud:agreement-42:pdf \
  --revision 4 --event-id MAP-4 --occurred 1777593600 --available 1777593660 \
  < packs/dora/supplier_drift/fixtures/inventory.csv >> "$work/events.jsonl"
python -m business_sensors run packs/dora/supplier_drift/sensor.yaml --database "$work/state.db" < "$work/events.jsonl"
```

Expect quiet for RISK-1 and an open priority 3 finding for MAP-4. This short
exercise deliberately omits the model and intermediate events. The output
shows `model_status: unavailable`. The owner-supplied classification still
triggers the review. The longer Docker story shows how a model can detect
the risk a month earlier.

For your own application, change the IDs and timestamps and replace both
CSV exports. Keep the two sources separate. Use --approved only for a trusted
Risk export. Confirm a snapshot is complete before passing --complete. A
partial file may silently remove a dependency. The converter rejects empty
files. To retire all uses, publish an explicitly verified complete empty
functions list through your own integration.

## Run with a live model

Export SENSOR_ENDPOINT (full HTTPS chat-completions URL), SENSOR_MODEL
and optionally SENSOR_TOKEN in the calling shell. Use a provider approved
for the data. Start with the fictional events supplied here.

```sh
docker compose run --build --rm \
  -e SENSOR_ENDPOINT -e SENSOR_MODEL -e SENSOR_TOKEN \
  d39 python -u -B -m packs.dora.supplier_drift.demo --live
docker compose --profile dora down -v
```

A live judge can disagree about MAP-2 or MAP-3. Inspect the reason and compare
it with the original use descriptions. The demo exits with an error on an
unavailable judge in live mode after printing any fallback findings. Never
copy raw customer files or contract text into the use description.

For repeatable replay without Docker, install the YAML extra above and run

```sh
python -m business_sensors validate packs/dora
python -m business_sensors replay packs/dora/supplier_drift/sensor.yaml \
  --records packs/dora/supplier_drift/fixtures/answers.json < packs/dora/supplier_drift/fixtures/events.jsonl
```

## How to integrate changes after purchase

- **New arrangement.** Assign a tenant and a stable supplier, agreement and
  service key. Use the same key across both systems. Send the first complete
  snapshot from each. A missing baseline opens a review on observed use.
- **New feature or proposed use.** Ask the product owner to describe the
  dependency before going live. Rebuild the full snapshot from the catalogue.
  An individual webhook can initiate that export. Never send a delta as a
  complete snapshot. Include proposed uses in the description if reviewing
  them before launch. The sensor does not block a release.
- **Classification or fallback change.** Republish the updated catalogue even
  if no software was deployed. Removing a dependency also requires a fresh
  snapshot. This version screens additions and changes, not removal-only drift.
- **Reassessment.** Risk sends a new approved snapshot after the decision.
  Rejected changes stay outside the approved baseline. Track open cases in
  a case system, including any decision to tolerate risk.

Each source increments its own positive integer revision. A later arrival
with an older revision is ignored. A conflicting repeat revision, invalid
field or incomplete snapshot yields unknown and leaves the previous state
intact. Correct the data and publish a new event ID. The default limit is
25 functions per snapshot. Persist the runtime database across restarts.

## What the judge can decide

The [YAML](sensor.yaml) declares the input topics, limits, question and internal
priorities. The [evaluator](sensor.py) compares function
IDs, descriptions and classifications. It sends approved functions, changed
uses and their previous observations to the judge. Any description change,
including a wording change, can trigger evaluation. Only a function ID,
classification and description are selected. An ID or description may itself
contain sensitive information. Redact at the source.

| Situation | Default outcome |
| --- | --- |
| Newly supported or changed critical or important function | Priority 3, critical_gap |
| No signed-off baseline for a standard use | Priority 2, missing_assessment |
| Material change identified by the judge | Priority 2, material |
| Unknown classification, uncertain answer or model unavailable | Priority 1, uncertain unless a stronger rule applies |
| Routine difference on a standard function | Quiet |

Each finding carries the assessment and dependency event IDs, the gaps,
evidence and model status. The highest applicable numeric priority wins.
Exact repeats do not trigger another model call. Follow up on unavailable
judgments manually. A later identical snapshot does not retry them.

## Regulatory context

[DORA Articles 3, 28, 30 and 31](https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng)
distinguish the importance of a business function from formal designation of
an ICT provider as critical. This sensor flags a possible gap in the scope
of an arrangement. It never designates a provider or sends a notification.

Have Compliance assess the actual facts, register updates, contract and exit
arrangements, and whether timely notification is due under Article 28(3).
Planned arrangements supporting critical or important functions and a function
becoming critical or important warrant particular attention. An alert alone
does not establish that either legal condition is met. The priority scale and
model labels are project choices. See the [rollout guide](../README.md) for
broker integration and human follow-up.
