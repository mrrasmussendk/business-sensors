# Forgotten incident lessons

**A rejection from the network does not tell us what the settlement platform did.**
During the 27 February 2025 TARGET disruption, some queued messages rejected
by the network provider were ultimately processed. See the [ECB post-mortem, page 8, note 5](https://www.ecb.europa.eu/press/intro/publications/pdf/ecb.miptopical251107.en.pdf#page=8).

Our bank, lesson PIR-27 and proposed changes are fictional. The example explores
a duplicate-processing risk. It makes no claim that the ECB duplicated instructions.

After the incident, the bank decides to check final platform status before any
resend and hold unknowns for manual review. Six months later a new team changes
the procedure. The incident ticket is closed. **The change is the trigger.**

## Try it

From the repository root, use the [Docker commands](../../../README.md) or run locally.

```sh
python -m pip install '.[yaml]'
sensors validate dora/forgotten_lessons
sensors simulate dora/forgotten_lessons
sensors backtest dora/forgotten_lessons
```

Expect three judgments and two reviews. The runtime labels the second review
`remind` because both changes affect the same service and issue. Check
`details.decision` for the judgment. The demo prints results to stdout.
It does not send notifications or issue settlement instructions.

## Connect a bank

1. **Incident manager** approves [a versioned lesson](knowledge/lessons/replay.json)
   after a post-incident review. Publish it through your own approval process.
   Only approvers should be able to update this document.
2. **Change system** sends a webhook when a Git runbook or ServiceNow change is
   proposed. Your connector authenticates the source, extracts the actual proposed
   text and maps the service using your asset register. Use a unique revision ID.
3. **Intake** reads one configured JSON file via [OpenLore](https://github.com/aakarim/OpenLore/blob/main/docs/concepts/transports.md).
   Bind one provider per tenant and service. Use HTTPS and a read-only token limited
   to that docset. The event and model cannot supply shell commands. This first
   version checks one known lesson per binding. It does not search arbitrary tickets.
4. **Sensor** applies [the YAML](sensor.yaml). Code checks tenant, service, lesson ID,
   approval and the publication window. The model assesses meaning, including
   equivalent wording or missing context. Code checks both quotes are present
   verbatim. A quote can be genuine and still misinterpreted.
5. **Recovery owner** receives findings from the runtime outbox via your dispatcher.
   Attach the finding ID, revision and both passages to the change ticket. Acknowledge
   after delivery. A quiet result never grants permission to deploy.

```mermaid
sequenceDiagram
    participant Intake
    participant Memory as Knowledge provider
    participant Store as Event store
    participant Sensor
    participant Owner
    Intake->>Memory: Read fixed approved document
    alt Missing, expired or out of scope
        Intake->>Store: Save revision without a lesson
        Store->>Sensor: Deliver revision
        Sensor->>Owner: Manual review, no model call
    else Valid snapshot
        Intake->>Store: Save revision, lesson and digest
        Store->>Sensor: Deliver frozen event
        Sensor->>Sensor: Compare text and verify quotes
        alt Conflict or insufficient evidence
            Sensor->>Owner: Review finding
        else Consistent
            Sensor-->>Store: Quiet result
        end
    end
```

### Intake example

This snippet assumes your connector supplies authenticated `revision_id`,
`proposed_text`, `changed_at` and `received_at`. Times are UTC epoch seconds.
Use the actual intake cutoff for `received_at`. Publication is inclusive and expiry exclusive.

```python
import os
from business_sensors import Event
from business_sensors_openlore import OpenLore
from business_sensors_dora.forgotten_lessons.sensor import capture

provider = OpenLore("https://lore.example.org", "/lessons/replay.json",
                    os.environ["OPENLORE_TOKEN"])
revision = Event(revision_id, "recovery.revised", "demo-bank", "settlement",
                 changed_at, received_at, {"procedure": proposed_text})
frozen = capture(revision, provider, "PIR-27")
```

Serialize `dataclasses.asdict(frozen)` once and persist it before publishing to
your broker. Redeliver that exact event on retries. Restrict publish access to
trusted intake. SHA-256 detects changes to the lesson but cannot authenticate
its author. Keep full text and model records in access-controlled storage.

A different provider implements [KnowledgeProvider](../../../src/business_sensors/core/knowledge.py)
by returning the same JSON object from `read()` or raising `Unavailable`.
The bundled OpenLore container permits anonymous reads of synthetic data on an
isolated loopback network. Never reuse that policy for business documents.

### Live inference and historical replay

The Docker demo re-reads the lesson when OpenLore is enabled and expects the
recorded answers to match the supplied fixture. A changed lesson requires a
fresh evaluation. For a live model, configure `SENSOR_ENDPOINT` with a trusted
chat-completions URL, `SENSOR_MODEL` with a versioned model ID and optionally
`SENSOR_TOKEN`. This command sends the synthetic passages to that endpoint.

```sh
sensors run dora/forgotten_lessons --database reviews.db --live \
  --model-id "$SENSOR_MODEL" < packs/dora/forgotten_lessons/fixtures/events.jsonl
```

```mermaid
sequenceDiagram
    participant Analyst
    participant Replay
    participant Archive
    Analyst->>Replay: Backtest prior revisions
    Replay->>Archive: Read frozen events and recorded answers
    Archive-->>Replay: Evidence as captured
    Replay->>Replay: Match event, model, prompt and evidence
    alt Matching record
        Replay-->>Analyst: Reproduce judgment
    else Record missing or quote invalid
        Replay-->>Analyst: Uncertain, review required
    end
```

Use `Runtime.recordings()` to export answers. Pass them with `--records`, the
original model ID and frozen JSON Lines with `--events` to `sensors backtest`.
Keep the original sensor version too. Today's OpenLore contents cannot prove
what was known historically. Replay never queries the current document or model.

[DORA](https://eur-lex.europa.eu/eli/reg/2022/2554/oj/eng) Article 13(3) concerns
incorporating lessons into ICT risk assessment. Article 12(7) addresses recovery
checks and reconciliation. This review helps surface a possible omission.
The bank still needs to assess the risk and test whether recovery actually works.
