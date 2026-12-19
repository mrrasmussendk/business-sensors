# D11 · Recurring incident review

A monthly screening example for a fictional bank's payments service. A model
proposes which incidents share an apparent cause. A deterministic evaluator
calculates impact. A qualified reviewer decides what to do. The pack cannot file
a report or certify compliance.

## Run from the repository root

```sh
docker compose -f compose.dora.yaml up --build --exit-code-from d11
docker compose -f compose.dora.yaml down -v
```

This one-shot demo sends [six simulated events](incidents.jsonl) through
Redis Streams, consumes them with the standard sensor runtime, reads back the
finding and checks its contents. It deletes its temporary streams and uses
in-memory SQLite. [answers.json](answers.json) is a hand-authored test double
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
docker compose -f compose.dora.yaml run --build --rm \
  -e SENSOR_ENDPOINT -e SENSOR_MODEL -e SENSOR_TOKEN \
  d11 python -u -B -m examples.dora --live
docker compose -f compose.dora.yaml down -v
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
sensors replay packs/dora/d11.yaml --records packs/dora/answers.json < packs/dora/incidents.jsonl
sensors run packs/dora/d11.yaml --live --model-id "$SENSOR_MODEL" --database d11.db < packs/dora/incidents.jsonl
```

Use a fresh database for another run. A changed question, model, input or
version requires matching recordings for replay. The CLI writes diagnostics
to stdout. Only findings go to the broker outbox. Monitor unknown evaluations
separately because they do not produce findings.

## Event contract and scope

[The YAML](d11.yaml) chooses trigger topics, workload limits, the grouping prompt,
version, thresholds and output. [The schema](../../business_sensors/d11.schema.json)
pins legal constants for this version. [Python](../../business_sensors/d11.py)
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
