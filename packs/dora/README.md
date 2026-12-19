# DORA · A practical guide for software owners

The EU Digital Operational Resilience Act (DORA) addresses how financial
entities handle disruption to their technology and services. These examples
help people spot changes that deserve investigation. They do not determine
your legal obligations.

| Question | Trigger | Evidence | Who acts |
| --- | --- | --- | --- |
| [Customer impact · Are employers complaining about this outage?](customer_impact/README.md) | Outage, contact, monitoring update or review | Service mapping, downtime and redacted messages | Incident lead |
| [D37 · Did the exercise test the claim?](recovery_testing/README.md) | Report finalised | Plan, claim, activity log and selected supporting records | Continuity owner |
| [D39 · Has use changed before the inventory was updated?](supplier_drift/SIGNALS.md) | Usage growth or operational changes | Recent workflow metrics, approved scope and current catalogue | Product owner and third-party risk |
| [D39 · Has the business outgrown the supplier assessment?](supplier_drift/README.md) | A new approval or a changed dependency | The last approved use and the previous and current uses | Software owner and third-party risk |
| [D11 · Do several small incidents have a larger combined impact?](recurring_incidents/README.md) | A monthly review event | Incident evidence and service impact figures | Incident manager and compliance |

D11, D37 and D39 are project identifiers. They are not article numbers. The demos
use separate fictional cases. You can adopt each sensor independently.

## From purchase request to production

Suppose Lending wants to buy a PDF service. Start with one agreement and
one service. A spreadsheet export is enough for the first trial.

| When | Team and source | What to send or do |
| --- | --- | --- |
| Before signing | Procurement and Risk, contract register | Allocate an agreement and service ID. Record the intended use and assess whether it supports a critical or important function. Complete applicable pre-contract reviews before proceeding. |
| After approval | Risk, approved assessment | Publish a complete `supplier.assessed` snapshot with only the uses actually signed off. |
| Before a team relies on the service | Product owner, software request or service catalogue | Describe the proposed dependency, the consequence of failure and the available fallback. Include it in a full `supplier.dependencies-changed` snapshot. |
| At rollout and whenever scope changes | Architecture and business owners | Republish the full snapshot after a new integration, removal, classification change or loss of a fallback. Reconcile inventory periodically to catch missed updates. |
| When a finding arrives | Third-party risk | Check the source records. Assign an owner and due date. Decide whether to revise the assessment, restrict use or request more evidence. Record the decision separately. |
| After a disruption | Incident manager and Finance | Assess the individual incident immediately. Supply the agreed impact data to D11. A dashboard, ticket and vendor alert for one outage should produce one incident. |
| Each month | Operational resilience team | Check completeness and issue the D11 review trigger for each applicable service. Escalate missing feeds, missing triggers and unknown results. |

**Keep two independent records.** If the inventory export automatically
overwrites the approved scope, D39 will see two identical records and miss the
change. A proposed use must never approve itself.

## What must an integration send?

Each event has a stable ID unique within the tenant, an event type, a tenant
(the financial entity), an entity (the record being watched), two timestamps
and a data object. Use UTC Unix seconds. `occurred` marks the business change.
`available` marks when the sensor could first know it. Preserve both on retry.
Deliver events in availability order per tenant.

| Sensor | Example entity key | Keep together |
| --- | --- | --- |
| Customer impact | `INC-42` | One continuous service outage and its contacts, checks and review |
| D37 | `DR-01-v1` | Objective, report, operator log and selected attachments for one exercise version |
| D39 | `DocCloud:agreement-42:pdf` | All snapshots for that supplier agreement and service |
| D11 | `payments` | All incidents and review triggers for that service |

Keep a mapping from business services to agreements in your catalogue.
A new supplier does not automatically create a new D11 service. Multiple
suppliers may contribute to a single payments outage. An upstream integration
must resolve those relationships and avoid counting the outage twice.

## Move beyond the demo

1. **Start with replay.** Use synthetic or approved redacted records, compare
   the results with reviewer expectations and investigate missed cases.
2. **Connect one source.** Convert change notifications or periodic exports
   to the event format. Validate identifiers and completeness before publishing.
   Never send customer names, scanned agreements or raw ticket histories by default.
3. **Run a durable worker.** The Compose demos discard their data. In your
   deployment keep one writer per SQLite state file, persist it on a protected
   volume and use a dedicated consumer group or queue. [Broker setup](../../BROKERS.md)
   explains retries and acknowledgments. Load the whole folder with
   `load_sensors("packs/dora")` or select one YAML file. For a live model,
   supply a configured Runtime as in the example below.
4. **Connect a case system.** Consume `sensor.findings` and deduplicate by
   `finding_id`. Correlate D39 updates by tenant, entity and issue. Record the
   original evidence, assignee, disposition and follow-up. A quiet event does
   not close an existing case. Monitor evaluation diagnostics separately.
5. **Operate the feeds.** Alert on stale source data, unknown evaluations,
   unavailable models and missed monthly ticks. Test restart and redelivery.
   Review evidence access, retention, model hosting and output accuracy before
   using actual business data.

### Example worker with a live model

Run from the repository root after installing `python -m pip install '.[yaml,redis]'`.
Configure REDIS_URL, SENSOR_ENDPOINT (full HTTPS chat-completions URL),
SENSOR_MODEL and optionally SENSOR_TOKEN outside the repository. Use a
dedicated test Redis instance first. This example waits for your producer to
publish events and uses the existing Redis adapter's payload format.

```python
import os
from business_sensors import ChatModel, Runtime, load_sensors
from business_sensors.brokers import RedisStreams, run_worker

model_id = os.environ["SENSOR_MODEL"]
model = ChatModel(os.environ["SENSOR_ENDPOINT"], model_id,
                  token=os.getenv("SENSOR_TOKEN"))
rules = load_sensors("packs/dora")
with Runtime(rules, "dora.db", model=model, model_id=model_id) as host:
    broker = RedisStreams.connect(os.environ["REDIS_URL"], "sensor.events",
                                  "sensor.findings", group="dora", consumer="worker-1")
    run_worker(host, broker, on_result=lambda r: print(r["event"], r["status"]))
```

This snippet prints a minimum diagnostic. In production track the reason for
unknown decisions and the model status on D39 findings. Model inference is
synchronous. The application stores plaintext events and model responses in
SQLite. Limit access and put retention and backup procedures in place.
