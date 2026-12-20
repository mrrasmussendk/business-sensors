# Example applications

Run these commands from the **repository root**. The stories use fictional
data. For the reusable runtime and API, see the [framework guide](../README.md).

- [Customer retention with Redis](#docker-proof-of-concept-for-customer-retention)
- [Find lessons across teams](#dynamic-discovery)
- [Check one known safeguard](#fixed-incident-lesson)
- [Verify a recovery report against PostgreSQL and replay the receipt offline](evidence/README.md)
- [Browse all DORA scenarios](#dora-examples)
- [Build an independent extension](custom_sensor/README.md)

## Dynamic discovery

Payments proposes **retry every transfer after a timeout**. The mortgage team
already learned that a missing response can hide a completed payout. Can the
sensor find that lesson even though the teams use different words?

**Choose collections once.** When a team publishes a new approved lesson to
the catalog, the next change can use it without editing YAML.

```yaml
knowledge:
  collections: [incident-reviews, recovery-procedures, risk-decisions]
  max_candidates: 3
```

```mermaid
sequenceDiagram
    participant PR as Payments PR
    participant S as Sensor
    participant K as OpenLore
    participant M as Model
    participant R as Reviewer
    PR->>S: Retry transfers on timeout
    S->>K: Read the approved catalog export
    K-->>S: Five lessons across teams
    S->>S: Filter, freeze and rank
    S->>M: Which share the failure mechanism?
    M-->>S: Mortgage payout and ledger recovery
    S->>M: Check each safeguard
    M-->>S: Conflicts with supporting quotes
    S->>R: Check final status before retry
```

Run from the repository root. Both demos use recorded model answers.

```sh
# Local JSON catalog
docker compose run --build --rm discovery

# Read the same catalog from OpenLore
docker compose -f compose.discovery.yaml up --build --exit-code-from discovery discovery
docker compose -f compose.discovery.yaml down
```

The example checks three proposals. Automatic retries trigger a finding,
verified retries stay quiet, and a reference to an unseen policy needs review.
The selector reads at most 32 eligible lessons per change.

[Connect a change feed, use a live model or replay evidence](../packs/dora/discovery/README.md)
· [Full YAML](../packs/dora/discovery/sensor.yaml)
· [Example catalog](../packs/dora/discovery/knowledge/catalog.json)

## Fixed incident lesson

A network rejected a settlement instruction, but the platform still processed it.
Months later, someone proposes **automatically resending every rejected instruction**.
Who remembers why that could send the same instruction twice?

The **forgotten incident lessons** sensor checks the new procedure against an approved
lesson when a change arrives. A reviewer gets both passages while there is still
time to edit the runbook.

```mermaid
sequenceDiagram
    participant Change as Change system
    participant Sensor as Business sensor
    participant Lore as OpenLore
    participant Judge as Model
    participant Owner as Recovery owner
    Change->>Sensor: Proposed recovery revision
    Sensor->>Lore: Read approved settlement lesson
    Lore-->>Sensor: PIR-27, version 2
    Sensor->>Sensor: Check scope and freeze evidence
    Sensor->>Judge: Compare both passages
    Judge-->>Sensor: Possible conflict and quotes
    Sensor->>Owner: Review automatic resend
```

Run either demo from the repository root. Both use recorded model answers and need no API key.

```sh
# Frozen lessons, no knowledge server
docker compose run --build --rm lessons

# Real OpenLore server with a synthetic incident lesson
docker compose -f compose.lessons.yaml up --build --exit-code-from lessons lessons
docker compose -f compose.lessons.yaml down
```

| Proposed change | What you see |
|---|---|
| Automatically resend all rejected instructions | `gap` with both passages |
| Check final status and send unresolved items to a person | `quiet` |
| Follow a checklist the sensor cannot see | `uncertain` for manual review |

[See the real incident, YAML, system connections and offline replay](../packs/dora/forgotten_lessons/README.md).

## DORA examples

Imagine you work at a bank. Here are six questions the bank wants answered.

- [Discovery · Did another team already encounter this failure?](../packs/dora/discovery/README.md)
- [Forgotten lessons · Will this change repeat a past mistake?](../packs/dora/forgotten_lessons/README.md)
- [Customer impact · Can support conversations change an incident classification?](#customer-impact)
- [D37 · Did the recovery drill really prove what the report says?](#d37-recovery-drills)
- [D39 · Could a supplier now stop us issuing mortgages?](#d39-supplier-risk)
- [D11 · Could two closed tickets be one bigger problem?](#d11-recurring-incidents)
- [How do we connect our own systems?](#how-do-we-connect-our-own-systems)

D37, D39 and D11 are project names for examples inspired by the EU Digital Operational Resilience Act (DORA). Each can produce a **finding**, a message for someone to investigate. The bank makes the final decision.

## Customer impact

**IT sees a payment outage. Support sees employers who cannot pay staff. Who connects the two?**

A bank's payroll approval screen freezes when the second signer approves a batch.
Support receives “Vi kan ikke godkende vores lønudbetalinger.” The customer never
mentions the incident number. The sensor brings relevant conversations to the
incident lead while IT works on recovery.

```mermaid
sequenceDiagram
    participant IT as Monitoring
    participant S as Sensor
    participant CRM as Support
    participant AI as Model
    participant R as Incident lead
    IT->>S: Payroll approvals unavailable
    CRM->>S: Redacted messages and client IDs
    S->>AI: Symptom and unfamiliar text only
    AI-->>S: Related, unrelated or uncertain
    S->>R: Review complaint references
    IT->>S: Still down after two hours
    S->>R: Urgent reassessment
    R->>S: Confirm repeated complaints and visibility
    S->>R: Major incident criteria met on this path
```

Run the three simulations with Redis Streams. The default uses scripted labels
and a simulated reviewer. It needs no API key.

```sh
docker compose up --build --exit-code-from impact impact
docker compose --profile dora down -v
```

| Same 127-minute outage and 300 contacts | Result on this path |
| --- | --- |
| A · Enquiries and complaints about other issues | No escalation |
| B · Related complaints from 167 employers | Review → urgent → major after confirmation |
| C · The same complaints from one employer | No escalation |

[Run with a live model, see the evidence and connect your systems](../packs/dora/customer_impact/README.md)
or [inspect the YAML](../packs/dora/customer_impact/sensor.yaml). No report is sent to a regulator.

## D37 recovery drills

**The bank says it can release payments without its supplier. Did it prove that?**

A bank rehearses losing contact with Northstar, its payments provider. The exercise report says PASS. A payment settled at 09:18. The operator’s log sends anyone looking for the second approval to the notes from a conference call.

D37 starts when the report is finalised. The model can ask for those notes. Consider three versions of the same exercise.

| What the notes reveal | What the reviewer learns |
| --- | --- |
| At 09:16 Northstar provided the signature needed to release the payment. | The payment went through, but the bank depended on the provider it was supposed to do without. |
| At 09:22 Northstar signed the attendance sheet. Two bank officers had released the payment at 09:18. | The signature acknowledged attendance. It did not authorise the transfer. |
| The notes say only that Northstar joined the call. | Ask for the approval trail before drawing a conclusion. |

Searching for “Northstar” and “signature” finds both signatures. Understanding what the person signed and whether it enabled the payment is the part we ask a language model to do.

> **Example message for the continuity team**
>
> Check the claim of independent release. The bridge notes say the transfer was blocked until Northstar signed at 09:16. Verify the approval trail and repeat the exercise with the supplier unavailable if confirmed.

To connect your bank, export the approved objective from the continuity plan, the final claim from the exercise report and the activity record from Operations. Link them by exercise ID and version. Include approved excerpts from call notes when available. [See the integration steps, evidence and comparison with rules](../packs/dora/recovery_testing/README.md).

## D39 supplier risk

**Could a supplier now stop us issuing mortgages?**

The bank buys a PDF tool for internal reports. Risk approves that use. Months later the mortgage team adds a preview button for staff. If the PDF tool goes down, staff can still issue offers.

Then the team puts the feature in the customer portal. A recovery exercise reveals that the old way of issuing offers no longer works. **The software inventory still says “optional staff preview”.** How would Risk find out?

### Where does the evidence come from?

| What we want to know | Where the bank can look | What to send to D39 |
| --- | --- | --- |
| What did Risk approve? | Procurement’s agreement record and Risk’s signed assessment | The agreement ID and the full list of approved uses |
| What do teams say they use it for? | Software inventory or service catalogue | A separate list of current uses and the business owner’s assessment of each function |
| Are more people using it? | Successful PDF requests in the lending portal’s audit log | Weekly counts of distinct people for the mortgage workflow |
| Is the tool spreading? | Department directory, application connections and Finance records | Changes in department count, connected applications and comparable spend |
| Can customers still get an offer during an outage? | Product release records and a test of the backup procedure | Whether customers now use the feature and whether the alternative still works |

**How can we count people if the whole bank shares one API key?** The PDF provider may see one account. The lending portal knows which signed-in employee requested each document. A local job counts each person once per week, excludes failed requests and automated jobs, and sends only the totals. If all you have is an invoice for 10,000 PDFs, the number of people is unknown.

### What causes a review?

In the demo, weekly users grow from two to five. That triggers an investigation. The AI compares the approved use, the catalogue description and recent activity. It finds no reason yet to think an outage would stop work.

When customers start using the feature, the AI flags the mismatch with the staff-only description. When the fallback fails, a fixed rule requires follow-up even if the AI disagrees. **A single automated step can be essential even if nobody signs in.**

> **Example message for the supplier risk team**
>
> The catalogue describes an optional staff preview. Customers now use this service, and the fallback test failed. Ask Lending to demonstrate how it would issue a mortgage offer during an outage. Review the supplier assessment with Procurement.

The software owner corrects the inventory. Risk independently records what it approves. Keeping these records separate prevents a new use from approving itself.

[See the complete investigation](../packs/dora/supplier_drift/SIGNALS.md) · [Try an inventory spreadsheet](../packs/dora/supplier_drift/README.md#try-a-software-inventory-export) · [See the counting example](../CONNECTORS.md)

## D11 recurring incidents

**Could two closed tickets be one bigger problem?**

In February, card payments stall. The team fixes the fault and closes the ticket. In May, bank transfers fail. Another team restores service and closes its ticket. Each incident looks minor on its own.

**Who reads both tickets together?** At the monthly review, D11 looks back six calendar months. The AI reads the redacted technical notes and suggests that both teams saw the same router using an outdated network address. A March outage also affected payments, but its cause was an expired certificate.

### Where does the evidence come from?

| What we want to know | Where the bank can look | What to send to D11 |
| --- | --- | --- |
| What failed and why? | Incident tickets and engineers’ investigation notes | One assessed record per incident with an ID, service, start time, duration and short technical note |
| Who was affected? | Payment records and operations reports | Stable, pseudonymous customer and transaction IDs so repeat impact can be counted correctly |
| What did it cost? | Finance’s reconciled loss records | Costs attributable to each incident, in euro cents, without counting the same loss twice |
| How serious is the combined impact? | Service catalogue, Risk assessment and payment statistics | Service importance, impact assessments, customer population and normal transaction volumes |
| When should we check? | A monthly job run by the resilience team | A review request for each service after checking the data is complete |

### What causes a review?

The AI proposes which incidents belong together. Code checks the numbers against the configured rules. The incident manager verifies the proposed cause and the evidence.

| Ticket | Customers affected | Cost | Included in the router group? |
| --- | ---: | ---: | --- |
| February · INC-104 | 6 | €55,000 | Yes |
| March · INC-207 | 1 | €2,000 | No, separate certificate fault |
| May · INC-387 | 6 | €51,000 | Yes |

One customer appears in both router incidents. That gives **11 distinct customers out of 100** and **€106,000** in combined costs. In this example the service is critical, and the group exceeds both the 10% customer threshold and the €100,000 cost threshold.

> **Example message for the incident manager**
>
> Review INC-104 and INC-387 together. Both mention the same router fault. Confirm the shared cause and combined impact with Payments and Finance, then ask Compliance whether reporting is required.

The monthly check looks for patterns people missed. Keep assessing urgent incidents immediately. The sensor never files a regulatory report.

[Read the D11 calculation and assumptions](../packs/dora/recurring_incidents/README.md) · [Inspect the six sample events](../packs/dora/recurring_incidents/fixtures/events.jsonl)

## Try the stories on your laptop

From the repository root, run any example with Docker Compose v2. Each starts Redis, sends fictional records, checks the findings and prints PASS. The examples replay recorded judgments or use scripted AI answers so you can reproduce the story without an API key.

**D37** compares rules and two recorded LLM judgments on 12 fictional drills. Each agent identified two specific gaps the rules left uncertain. All approaches sent the same seven cases to a person.

```sh
docker compose up --build --exit-code-from d37 d37
docker compose --profile dora down -v
```

**D39** opens one review and sends a follow-up when the fallback fails.

```sh
docker compose up --build --exit-code-from signals signals
docker compose --profile dora down -v
```

**D11** publishes one finding covering the two related incidents.

```sh
docker compose up --build --exit-code-from d11 d11
docker compose --profile dora down -v
```

There is also a [D39 inventory-only demo](../packs/dora/supplier_drift/README.md#see-the-story-in-docker) showing how an updated approval resolves the mismatch.

## How do we connect our own systems?

Start with one exercise, supplier or payment service. Ask the owner for a small, redacted export. The repository includes CSV and JSON Lines readers, mapping examples and broker adapters. **Your team supplies access to the source systems, schedules the exports and connects findings to your case system.** Installing the framework alone gives it no access to bank records.

### 1. Agree on the identifiers

For D37, pair the signed report with the actual exercise log and the version of the plan the team tested. [Example payloads](../packs/dora/recovery_testing/README.md#what-to-send) show how to associate the records.

For D39, use the same agreement and service key in Procurement, Risk and the software inventory. In the demo that key is `DocCloud:agreement-42:pdf`. The portal calls the workflow `mortgage-offers`. If Finance calls it “Home Loans”, translate that name before sending the data.

For D11, map both teams’ incidents to the same service, `payments`. Merge duplicate tickets for one outage. Keep the same pseudonymous customer key across incidents so the sensor can recognise the overlap.

### 2. Turn an export into an event

An event is a small JSON record describing what happened and when the sensor could first know it. A YAML mapping tells the connector which columns to read. Try these commands in a Python 3.10+ virtual environment from the repository root. They print JSON locally.

```sh
python -m pip install '.[yaml]'

# D39 — two inventory rows become one complete snapshot for an agreement.
sensors connect examples/connectors/inventory.yaml \
  --metadata examples/connectors/inventory.json < packs/dora/supplier_drift/fixtures/inventory.csv

# D11 — five assessed tickets become five incident events.
sensors connect examples/connectors/tickets.yaml < examples/connectors/tickets.jsonl
```

For **D39**, copy the [inventory mapping](connectors/inventory.yaml) and [export metadata](connectors/inventory.json). Change the tenant, IDs, timestamps and column names to match your export. Check the expected row count at the source. Send a new **complete** snapshot when the inventory changes. Send approvals separately from Risk. For adoption changes, [run the weekly usage export](../packs/dora/supplier_drift/SIGNALS.md#1-count-people-at-the-source) on the portal logs.

For **D11**, copy the [ticket mapping](connectors/tickets.yaml). If the ticketing tool lacks customer impact or cost data, join the Payments and Finance records by incident ID before mapping. Treat missing data as incomplete. The last line of [incidents.jsonl](../packs/dora/recurring_incidents/fixtures/events.jsonl) shows the separate monthly review event your scheduler must send. Without that event, D11 stores the incidents but never starts the monthly comparison.

### 3. Automate delivery and give someone the finding

1. **Collect.** Have a scheduled job fetch an export, or have the source application notify your integration when a record changes. Keep credentials in the integration. Preserve event IDs and timestamps on retries.
2. **Deliver.** Use [Connector.send](../CONNECTORS.md#add-a-reader-or-send-to-a-broker) to publish mapped events to `sensor.events` through [Redis Streams, Kafka or RabbitMQ](../BROKERS.md). Deliver each tenant’s events in the order they became available.
3. **Evaluate.** Run the [example worker with a live model](../packs/dora/README.md#example-worker-with-a-live-model) using a protected, persistent database. The scripted demo answers only match their original examples. Review what data your chosen model may receive before enabling it.
4. **Act.** Connect a small consumer to `sensor.findings`. For example, have it create a supplier-risk case for D39 or link the related incident tickets for D11. Use `finding_id` to avoid duplicate deliveries. Assign an owner to check missing feeds and unknown evaluations too. Silence can mean the data stopped arriving.

[See the rollout checklist](../packs/dora/README.md) · [Read the connector guide](../CONNECTORS.md) · [Build your own sensor](../README.md#add-a-sensor-with-yaml)

---


## Docker proof of concept for customer retention

Run from the repository root with Docker Compose v2. The first run downloads images and Python dependencies.

```sh
docker compose up --build --exit-code-from poc
docker compose down -v
```

The demo starts Redis on an internal network and waits for a successful health check.
A producer writes synthetic tickets and usage changes to a Redis stream. The
[retention sensor](sensors/retention.yaml) checks for a drop of at least 40%,
then reviews recent tickets using recorded judgments. No API key is needed.
A 45% drop opens a finding for A. The repeated warning is suppressed.
A late cancellation ticket becomes visible before the next drop and raises
the severity. B is on holiday and C stays below threshold.

The [demo](poc.py) reads the output stream, checks the decisions
and acknowledgments, then deletes its two temporary streams. Expect exit code
zero and this final line from the poc container.

```text
PASS: 9 deliveries, 5 evaluations, 2 published findings, 0 pending.
```

This one-shot demo uses in-memory SQLite. For a long-running worker with
persistent state, see [broker setup](../BROKERS.md).

## Offline first run

After installing the package, run the bundled synthetic case from the project directory.

```sh
python demo.py
python -m unittest discover -s tests -v
```

Customer A triggers a warning, a repeat is suppressed, and a cancellation escalates it. A planned closure explains B's decline. C stays below threshold. D churns without generating an event. Measuring against all four eligible accounts reveals one detected churn out of two. The four recorded responses are illustrative fixtures. The demo makes zero model requests over the network.
