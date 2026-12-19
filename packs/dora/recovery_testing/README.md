# D37 · Did the recovery drill actually test the promise?

A bank needs to know whether it can release a payment while its provider is
unreachable. The test payment settles. The dashboard turns green. The real
question is **who made the release possible?**

D37 compares one claim in the final report with the exercise objective and
the account of what people actually did. It may ask for supporting records
before it answers. It does not need a data field saying that somebody broke
the exercise conditions.

## Follow one investigation

1. **The plan** says bank staff must release a payment during a total loss of
   contact with Northstar. The plan is the standard against which to check
   the claim.
2. **The report** claims independent release. Successful settlement alone
   would be a narrower claim.
3. **The operator log** records settlement at 09:18 and refers to bridge
   notes for the second approval. The log does not say who authorised it.
4. **The model requests the bridge notes.** It initially sees titles for
   those notes and a catering ledger. In both recorded runs it requests only
   the notes. The host retrieves the corresponding local passage.
5. **The notes** say the Northstar duty manager supplied the required
   signature at 09:16. The team could not release the transfer before that.
6. **The finding** shows the reviewer the four source passages and their
   event IDs. The reviewer can ask for the approval trail, check whether
   the intervention was permitted, correct the claim and arrange a retest.

Compare DR-01 with DR-05 in [the fictional records](fixtures/events.jsonl).
The first three passages are identical. In DR-05, the bank officers supplied
both approvals. The provider signed an attendance record after settlement.
D37 should leave that claim alone. In DR-03, the log says the provider joined
but omits who approved the payment. D37 should ask for evidence.

## What the software decides

| Outcome | Meaning | Action |
| --- | --- | --- |
| gap | A claimed success appears to depend on a resource excluded by the exercise. | Publish a priority 2 review with source passages. |
| uncertain | Evidence is inconclusive, missing or unusable. | Publish a priority 1 request for manual investigation. |
| consistent | The evidence supports the narrow claim, or the report honestly limits what was tested. | Quiet. No approval or compliance certificate. |

A tabletop discussion that only claims to rehearse escalation is different
from a report claiming that a payment was actually released. Likewise, an
observer's presence can be harmless. Ask whether the disputed action enabled
the claimed outcome.

The [YAML](sensor.yaml) sets topics, model instructions, budget, evidence window
and internal priorities. [Python](sensor.py) enforces record
scope, identifiers, input limits, the two-call ceiling per assessment and
the output format. Only an allowlisted record ID can be requested. There is
no model-selected URL, file path, database query or outbound action.

The validator requires references for all passages shown. It copies source
text from the stored events. It cannot verify that the model's explanation
logically follows from those passages. Input text is untrusted. A prompt
injection or an omitted exception could still change a judgment. A model
can also overlook an attachment. Put all essential evidence in the core
passages, review a sample of quiet cases and require human confirmation.

## Reproduce the comparison

Run from the repository root with Docker Compose v2.

```sh
docker compose up --build --exit-code-from d37 d37
docker compose --profile dora down -v
```

The example sends synthetic records through Redis Streams, reads the findings
back, checks delivery and prints a side-by-side comparison and an example
finding. It uses isolated temporary streams and an in-memory database.

To run without Docker or credentials in a Python virtual environment:

```sh
python -m pip install '.[yaml]'
python -m packs.dora.recovery_testing.demo
```

| Method | Exact labels out of 12 | Specific gaps | Uncertain | Quiet | Total for review |
| --- | ---: | ---: | ---: | ---: | ---: |
| English rules | 10 | 2 | 5 | 5 | 7 |
| Recorded agent A | 12 | 4 | 3 | 5 | 7 |
| Recorded agent B | 12 | 4 | 3 | 5 | 7 |

The [rule comparator](drill_rules.py) sees all the passages,
including attachments. It looks for actors near actions, negation, observer
language, timing and explicit limits on exercise scope. It solved the
signature pair. Its two misses were more interesting.

- **DR-09.** The branch was meant to be sealed. A printed routing schedule
  left that branch in a binder. Staff needed it to send the batch.
- **DR-12.** The original site and its equipment were meant to be unavailable.
  The controller relayed the required code using the only working phone there.

The rules left these unresolved. Both agents connected the operational detail
to the exclusion in the plan. **No method reduced the review queue.** If the
only goal is deciding which items a person should open, these examples offer
no evidence that the extra model cost pays for itself.

### What these results can tell us

The two agents first debated candidate use cases, then received the same 12
synthetic cases in a batch without the answer key. They already knew the
general exercise pattern. Each requested additional evidence twice and got
only the requested notes. [A](fixtures/answers.json) and [B](fixtures/judge-b.json)
contain those recorded responses, keyed for deterministic replay. The 14
lookups per run represent 12 assessments and two follow-ups. Replay does
not call an external model. The two agents are not independent model families.

The [expected labels](fixtures/expected.json) are author judgments. This is a
small designed demonstration using one hand-written rule set, not a held-out
production study or a legal opinion. A team could extend the rules to catch
these phrases. Where a trusted approval trail already identifies every actor
and required resource, check it directly.

Before adopting this, have two continuity specialists independently label
unseen exercises. Resolve disagreements and freeze the test set. Compare
against existing controls on missed gaps, incorrect allegations, unnecessary
reviews, evidence accuracy, cost and median reviewer minutes. Include
legitimate simulation aids, incomplete records and pressure to mark a drill
successful. Keep the simpler approach if the model adds no measurable value.

### Try another model

Set SENSOR_ENDPOINT to a trusted HTTPS chat-completions endpoint, SENSOR_MODEL
to its model ID and SENSOR_TOKEN if required. Start with the fictional inputs.

```sh
python -m packs.dora.recovery_testing.demo --live
```

This actually sends the passages and attachment titles to your model.
The program scores its predictions after evaluation and flags fallback
responses. PASS means the run completed. It is not a minimum accuracy score.
To inspect one offline trace, including the source references:

```sh
python -m business_sensors replay packs/dora/recovery_testing/sensor.yaml \
  --records packs/dora/recovery_testing/fixtures/answers.json < packs/dora/recovery_testing/fixtures/events.jsonl
```

## What to send

Start with one approved exercise and one claim. Assign the bank to tenant
and give the exercise version a unique entity key. Split multi-claim reports
into separate cases. Export reviewed, redacted excerpts rather than entire
documents. An integration you control must collect them.

| Source team | Example system | What the integration should publish |
| --- | --- | --- |
| Resilience owner | Approved continuity plan or exercise brief | P, the tested objective, outage conditions and permitted exceptions |
| Exercise lead | Final report in the governance system | R, the actual outcome claimed, including any limitations |
| Operations | Exercise timeline or ticket history | L, the actions taken and their order |
| Exercise recorder | Call notes, test controller records or approval log | Optional supporting passages, each with a separate letter and descriptive title |
| Report owner | Final approval webhook or scheduled export | One drill.report-finalized event referencing the exact versions above |

For example, the integration first sends an operator record like this.

```json
{"id":"DR-01-L","tenant":"demo-bank","entity":"DR-01-v1","type":"drill.document","occurred":1775000102,"available":1775000102,"data":{"ref":"L","title":"Operator log","text":"Release pending at 09:11. See bridge notes for how the second approval was handled. Settled 09:18."}}
```

After sending the objective, report, log and attachments, send the trigger.

```json
{"id":"DR-01-review","tenant":"demo-bank","entity":"DR-01-v1","type":"drill.report-finalized","occurred":1775000110,"available":1775000110,"data":{"documents":{"P":"DR-01-P","R":"DR-01-R","L":"DR-01-L","A":"DR-01-A","B":"DR-01-B"}}}
```

Use [the broker worker](../README.md#example-worker-with-a-live-model) with
`load_sensors("packs/dora/recovery_testing/sensor.yaml")`. Send records to sensor.events and
route sensor.findings to the continuity team. Keep event IDs unique within
the tenant. Preserve UTC seconds on retry, deliver in availability order,
and store a link back to each original document using its event ID.
Use an authenticated source to assign roles and version IDs. Neither the
model nor this example validates the authenticity of exported documents.

The default window is 180 days before the trigger becomes available. The
worker accepts at most 20 records per exercise version in that window,
2,500 characters per passage, and 40 investigation calls per tenant per UTC
day. A document must already be available and cannot have occurred after
the review event. Missing referenced records, invalid answers, exhausted
budget and unavailable models create manual reviews with method fallback.
A corrected report needs a fresh review ID. Use a new exercise version and
new document IDs for a revised evidence pack.

The database stores plaintext evidence. Findings also include the passages
the reviewer needs. Apply redaction, access controls and retention to the
entire path, including any case system and logs.

## Why this case won

| Candidate | Judgment that might benefit from language understanding | Reason for the decision |
| --- | --- | --- |
| D37 exercise evidence | Did an excluded resource actually enable the claimed success? | One bounded claim, observable actions and close counterexamples. |
| D45 exit feasibility | Can the migration plan work under the supplier's termination terms? | Strong runner-up. Missing amendments or precedence clauses can reverse the result. |
| D41 subcontracting | Does a supplier notice change a material dependency? | Materiality depends on scope and the bank's risk assessment. |
| D11 incident grouping | Do different accounts suggest a shared cause? | Similar symptoms can come from different faults. Technical validation is essential. |
| Reputational impact | Are complaints about the same disruption recurring across different parties? | Coverage, attribution and deduplication can dominate the language task. |

[EU 2024/1774 Article 25](https://eur-lex.europa.eu/eli/reg_del/2024/1774/oj/eng)
addresses continuity testing, including challenging plan assumptions and
documenting results. D37 is a proposed review aid for those activities. It
does not determine whether an organisation has met the regulation.

Related sources include [EU 2024/1773 Article 10](https://eur-lex.europa.eu/eli/reg_del/2024/1773/oj/eng)
on exit plans, [EU 2025/532 Article 5](https://eur-lex.europa.eu/eli/reg_del/2025/532/oj/eng)
on subcontracting changes and [EU 2024/1772 Articles 2 and 8](https://eur-lex.europa.eu/eli/reg_del/2024/1772/oj/eng)
on reputational impact and major incidents.
