# D11 · Recurring incident review

A monthly screening example for a fictional bank's payments service. A model
proposes which incidents share an apparent cause. A deterministic evaluator
calculates impact. A qualified reviewer decides what to do. The pack cannot file
a report or certify compliance.

## Why would two closed tickets need another look?

In February a card payment failed. In May a transfer failed. The teams used
different words in their tickets. Both teams fixed the problem and closed their
tickets. The bank still needs to ask whether one recurring fault affected more
people than either team realised.

In this example both tickets mention the same router using an outdated
network address. The model suggests a connection. Software checks the numbers.
The incident manager checks whether that connection is real. A third outage
also affected payments, but the evidence points to an expired certificate.

## How to onboard a new application

Imagine you are adding a payment gateway to an existing payments service.

1. **Service owner** maps the gateway to the stable service ID `payments`.
   Confirm service criticality, whether it supports a critical or important
   function, and the population and transaction baselines with Risk.
2. **Incident management** exports an assessed incident when the investigation
   has enough evidence. Translate the ticket ID to a stable incident ID,
   its start to occurred, and publish time to available. Put a short, redacted
   technical finding in note. One outage may have several tickets. Merge
   them before publication. Keep the immediate major incident process running.
3. **Payments and Finance** reconcile affected client and transaction IDs,
   affected countries, outage intervals and distinct losses. For example,
   €55,000 becomes 5500000 cents. Preserve the same pseudonymous client ID
   across tickets so that the same person is counted once. Do not invent
   zeroes or false flags for missing data.
4. **The integration team** seeds up to six months of eligible history before
   the first review. Validate that the window is complete, including the old
   gateway during migration. If coverage is incomplete, set complete to false
   and resolve the unknown result. A new gateway alone does not reset history.
5. **The scheduler** sends one review event per service each month, even
   with no incidents. Use a stable ID such as `payments-2026-07-review`.
   Verify it ran. The sensor does not create its own timer.
6. **The reviewer** opens the linked incident records, validates the common
   cause and recalculates the impact with the service owner. Document any
   rejected grouping. Escalate confirmed cases through the entity's reporting
   process. Do not wait for this monthly job to handle an urgent incident.

For a concrete payload, see [incidents.jsonl](fixtures/events.jsonl). Each line
is a complete event. The second line shows INC-104 and the last line shows
the scheduler input. The [rollout guide](../README.md) shows how to receive
these continuously from a broker.

## Run from the repository root

```sh
docker compose up --build --exit-code-from d11 d11
docker compose --profile dora down -v
```

This one-shot demo sends [six simulated events](fixtures/events.jsonl) through
Redis Streams, consumes them with the standard sensor runtime, reads back the
finding and checks its contents. It deletes its temporary streams and uses
in-memory SQLite. [answers.json](fixtures/answers.json) is a hand-authored test double
keyed to the exact evidence and prompt. No model or credentials are required.

| Evidence available on July 1, 2026 UTC | Decision |
| --- | --- |
| OLD, Dec 31 | Outside the six-calendar-month window |
| INC-104, Feb 1 | Router R7 retains an obsolete DNS entry, 6 clients, €55,000 |
| INC-207, Mar 3 | Unrelated certificate expiry, separate group |
| INC-387, May 4 | Same resolver fault, 6 clients, €51,000 |
| MAJOR, Jun 2 | Already in the individual major-incident process |

The two R7 incidents share client C6. Their union has **11 of 100 clients** and
their distinct costs total **€106,000**. Neither incident individually hits both
categories. The expected output is one finding with
`details.action = review_required`. Its group lists the incident IDs, proposed
cause, all category results and aggregate totals. Severity 3 is an internal
triage priority. The outer status open or remind is the framework's delivery state.

## Run with a live model

Use a trusted HTTPS chat-completions endpoint accepting messages and returning
JSON object text in choices[0].message.content. Export SENSOR_ENDPOINT (full
URL), SENSOR_MODEL and optionally SENSOR_TOKEN in the calling shell. Never
commit secrets. Only use synthetic notes for this exercise.

```sh
docker compose run --build --rm \
  -e SENSOR_ENDPOINT -e SENSOR_MODEL -e SENSOR_TOKEN \
  d11 python -u -B -m packs.dora.recurring_incidents.demo --live
docker compose --profile dora down -v
```

Live results can differ. The model sees incident IDs and notes only. It must
partition all eligible IDs exactly once, including singletons. Invalid,
uncertain or incomplete responses yield unknown and a failed demo run.
A valid response can still be wrong. Inspect the notes before accepting a
proposed cause. Treat model text as untrusted. Without Docker, the CLI supports
a local HTTP endpoint on loopback and an explicit live mode.

```sh
python -m pip install '.[yaml]'
sensors validate packs/dora
sensors replay packs/dora/recurring_incidents/sensor.yaml --records packs/dora/recurring_incidents/fixtures/answers.json < packs/dora/recurring_incidents/fixtures/events.jsonl
sensors run packs/dora/recurring_incidents/sensor.yaml --live --model-id "$SENSOR_MODEL" --database d11.db < packs/dora/recurring_incidents/fixtures/events.jsonl
```

Use a fresh database for another run. A changed question, model, input or
version requires matching recordings for replay. The CLI writes diagnostics
to stdout. Only findings go to the broker outbox. Monitor unknown evaluations
separately because they do not produce findings.

## Event contract and scope

[The YAML](sensor.yaml) chooses trigger topics, workload limits, the grouping prompt,
version, thresholds and output. [The schema](schema.json)
pins legal constants for this version. [Python](sensor.py)
implements calendar arithmetic, validation, grouping checks and decisions.
Ordinary sensors/v1 rules are unchanged.

Use one tenant per financial entity and one entity per stable service scope.
The standard envelope uses integer UTC seconds. Ingest in availability order.
Use one immutable event per incident with its actual start as occurred. Use
stable pseudonymous identifiers across the entire window.

- **incident.assessed** supplies a note, assessed major status, client and
  financial counterpart ID arrays, a map of transaction IDs to euro cents,
  affected EU country codes, duration and downtime in seconds and distinct
  qualifying costs in euro cents. Every flag is a required boolean for
  individually non-major incidents. Already-major incidents are excluded.
- **dora.monthly-review** is a required external trigger even in a quiet month.
  Schedule one per applicable scope each month, after ingestion. The demo
  simulates one tick. No scheduler is installed. The window ends at review
  availability and includes the corresponding UTC instant six calendar months
  earlier, clamped to the last valid day. Send a unique ID per review.
- A responsible owner supplies in_scope after determining applicability,
  complete after verifying history completeness, and positive service
  baselines for clients, counterparts, daily transaction count and daily value
  in euro cents. They must be valid for the whole window. The pack does not
  independently verify these assertions.
- Material changes in baselines, cross-service aggregation, incident amendments,
  overlapping intervals and shared costs require upstream reconciliation or
  specialist review. Never interpret a quiet result as assurance of entity-wide
  compliance. Review individual incidents promptly through a separate process.

## Regulatory mapping and implementation choices

See [EU 2024/1772, Articles 1–9](https://eur-lex.europa.eu/eli/reg_del/2024/1772/oj/eng)
and [DORA, Articles 16 and 18–19](https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng).
Article 8(2) excludes microenterprises and entities covered by DORA Article 16(1).
The monthly review considers at least two individually non-major incidents in
six months with the same apparent cause. For each proposed group, Article 8(1)
requires critical services and either the special 9(5)(b) condition or two
distinct other categories. The same screen checks individual classifications
for conflicts before requesting a grouping.

| Category | Test or upstream assessment |
| --- | --- |
| 9(1) | Clients above 10% or 100,000, counterparts above 30%, transaction count or value above 10% of the corresponding daily average, or relevant_party. Count this category once. |
| 9(2) | reputation records the Article 2 assessment. |
| 9(3) | Duration above 24 hours or downtime above 2 hours for services supporting critical or important functions (supports_cif). |
| 9(4) | At least two affected Member States using Article 4 assessments. |
| 9(5) | adverse_data_impact reflects point (a). access_9_5_b records the separately assessed access condition under point (b). |
| 9(6) | Costs above €100,000 or likely_over_100k based on the upstream estimate. |

critical_service is an Article 6 assessment, distinct from supports_cif.
The demo assumes accurate upstream determinations and uses integer comparisons,
unions of IDs and countries, sums of distinct costs and non-overlapping active
incident and qualifying downtime seconds, and logical OR for pre-assessed flags.
These aggregation choices are POC assumptions. Collective qualitative effects
and projected costs may need reassessment even when individual flags are false.
The pack cannot infer missing incidents, economic estimates or legal scope.
Over-capacity windows, invalid evidence and detected overlaps need manual
follow-up. Repeated monthly reviews can remind on the same group.

## Large client populations

For dense populations, an incident can replace its `clients` list with
`"client_index": "payments-v1", "client_bitmap": "b"`. The rightmost bit
represents ordinal zero, so hexadecimal `b` means ordinals 0, 1 and 3.
Use `"0"` for no clients. Keep the ordinal mapping stable and private in the
source system. Never reuse an ordinal within an index.

The pack combines masks with bitwise OR and counts set bits. Overlaps count
once. A 100,000-position mask uses 25,000 hex characters. The limit per row
is 2,500,000 characters. Mixed indexes or formats in a combined assessment
require review. A mask is sensitive and can reveal membership. Use the
original ID list for sparse populations where a bitmap would be larger.
The monthly review still reads a bounded incident window into memory.
