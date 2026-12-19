# Can support conversations change an incident classification?

**The incident lead sees 127 minutes of downtime. Support sees 167 employers
complaining about payroll. The sensor puts both facts in one case.**

[Sensor YAML](sensor.yaml) · [Simulation](demo.py) · [Rules](sensor.py)

## Run it

From the repository root, run the [Docker demo](../../../examples/README.md#customer-impact)
or use Python 3.10+.

```sh
python -m pip install -e '.[yaml]'
python -m packs.dora.customer_impact.demo
python -m packs.dora.customer_impact.demo --export B > case-b.jsonl
```

The example advances a simulated clock. You can inspect every input in the
export. Docker sends the events through Redis Streams, checks each published
finding against the runtime output and removes its temporary streams.

| Time UTC | Case B | Who decides |
| --- | --- | --- |
| 09:00 | Corporate payroll approval becomes partially unavailable | Monitoring and the service catalogue |
| 09:15:20 | Two distinct employers describe the failure. Open one review | Local triage rule |
| 11:00:00 | Exactly two hours. No escalation yet | Runtime |
| 11:00:01 | A fresh probe confirms continued downtime. Escalate with 167 candidate clients | Runtime |
| 11:07 | Service restored. Freeze downtime at 7,620 seconds | Monitoring |
| 11:08 | Reviewer confirms repetitive complaints and assesses visibility. Emit a major finding | Simulated incident lead and runtime |

The example chooses a late review to show the order of events. Review and
report promptly when the evidence warrants it. An earlier confirmation also
works. The next qualifying downtime event completes this path.

## Give the model one job

```mermaid
sequenceDiagram
    participant C as CRM connector
    participant S as Sensor
    participant L as Model
    participant I as Incident lead
    C->>S: Service, client key, message ID, redacted text
    alt Trusted complaint attribution
        S->>S: Use verified label
    else Identical text seen in this incident
        S->>S: Reuse judgment
    else New text
        S->>L: Symptom and text
        L-->>S: Related, unrelated or uncertain
    end
    S->>S: Count distinct business clients
    opt Uncertainty or several candidate clients
        S->>I: Review source message IDs
    end
```

“Why did payroll fees increase?” and “Payroll freezes when my colleague signs”
both mention payroll. Only the second describes this failure. A question like
“Is payroll down?” may need human review. Reviewers can cite messages the
model missed. They open the originals in the CRM.

The offline demo repeats four hand-written texts per case with scripted labels.
It tests the workflow. It cannot measure model accuracy. A and B have identical
timestamps and client IDs. B and C have identical text. C collapses the
contacts to one client. Each case makes four distinct text lookups.

To use a trusted chat-completions endpoint, set `SENSOR_ENDPOINT` to its full
URL, `SENSOR_MODEL` to the model name and optionally `SENSOR_TOKEN` in your
environment. Run with synthetic data first.

```sh
python -m packs.dora.customer_impact.demo --live
```

Live mode omits the scripted reviewer. Expect at most an urgent review.
Missing answers, malformed labels and exhausted budgets trigger uncertainty.
Compare missed incidents, unnecessary reviews and review time with existing
CRM labels on independently reviewed cases before deploying.

## Connect a bank

| Source | Publish | Required data |
| --- | --- | --- |
| Monitoring and service catalogue | `service.unavailable` | `service`, `symptom`, approved boolean `supports_critical_or_important` |
| Support export or webhook | `support.contact` | `service`, stable `message`, pseudonymous legal `client` key, redacted `text` or trusted `verified` label of `related` or `unrelated` |
| Monitoring probe | `service.still-unavailable` | `service` and observation time in the envelope |
| Recovery monitor | `service.restored` | `service` and actual restoration time |
| Authorised case workflow | `risk.complaints-assessed` | `reviewer`, `messages` IDs, `visibility` assessment and boolean `confirmed` |

1. Allocate one entity per continuous outage. Map the CRM product to the same service ID. Route candidate conversations by bank, service, affected cohort and time. The upstream connector supplies the incident ID. Keep ambiguous matches for review.
2. Use the same client key for all staff at one employer. Remove personal and account details **before** ingestion. The runtime persists input events. Restrict access and set retention externally.
3. Publish the outage first. Use UTC Unix seconds and deliver in availability order per bank. Send fresh checks during the outage, including just beyond two hours. A missing recovery message cannot prove continuous downtime. Monitor missing probes and unknown results.
4. Route findings to a case keyed by tenant and incident. Read current source messages before deciding. Findings are snapshots on stage changes. Enforce publisher permissions upstream, especially for review and verified labels. A reviewer string alone cannot authenticate anyone.
5. On confirmation, the reviewer attests to attribution, repetition across clients and consideration of visibility. A negative decision dismisses the cited messages. New evidence can reopen review. A major finding ends this demo case. Handle corrections and regulatory submissions in the bank's workflow.

An example support event follows. Its ID is unique within the bank.

```json
{"id":"crm-91","tenant":"bank","entity":"INC-42","type":"support.contact","occurred":1767604500,"available":1767604502,"data":{"service":"payroll-approval","client":"org-7","message":"m91","text":"Vi kan ikke godkende vores lønudbetalinger."}}
```

For a local integration test with your configured endpoint and a fresh SQLite file, stream the complete case without a simulated decision.

```sh
python -m packs.dora.customer_impact.demo --export B --live | python -m business_sensors run packs/dora/customer_impact/sensor.yaml --live --model-id "$SENSOR_MODEL" --database impact.db
```

Each finding contains the case key, event time, severity and `details` with
stage, downtime evidence, candidate client count, related and uncertain message
IDs, fallback IDs and any assessment reference. See [broker integration](../../../BROKERS.md).
The demo uses a single writer, synchronous inference and per-case memory.
Bound intake and isolate inference from time-critical processing before scaling.

## Legal boundary

[Delegated Regulation (EU) 2024/1772](https://eur-lex.europa.eu/eli/reg_del/2024/1772/oj/eng)
Articles 2, 3, 6, 8(1)(b) and 9(2)–(3) underpin this one path.
For an ICT service supporting a critical or important function, downtime
**longer than two hours** and confirmed reputational impact through repetitive
complaints from different clients can together meet the major incident test.
Two candidates open an internal review. There is no fixed legal complaint
count. Consider actual or likely visibility.

Other criteria may require reporting earlier. Silence from this sensor cannot
clear an incident. The example does not implement all classification routes,
reporting deadlines or submission under [DORA Article 19](https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng).
