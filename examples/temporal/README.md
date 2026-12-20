# D39 · What could the reviewer have known in May?

One supplier produces the signed PDF required to issue mortgage offers.
The function owner says the workflow is critical or important as of April 1.
The supplier assessment register says standard. Which classification did the
sensor have access to when it checked?

| Date in 2026 | Change | Result |
|---|---|---|
| April 1 | The register records `standard` effective April 1. | The original assessment is on file. |
| May 1 | The owner's April observation arrives. | D39 opens a review for the mismatch. |
| June 1 | Risk corrects the register to `critical_or_important` effective April 1. | A new check agrees with the owner. May's finding remains on file. |

This example checks two explicit records. It makes no regulatory determination
and needs no LLM. The [broader D39 pack](../../packs/dora/supplier_drift/)
can also use a model when the operational impact of a changed use is unclear.

## Run it

From the repository root, with Docker Compose v2 available, run

```sh
docker compose -f compose.temporal.yaml run --build --rm temporal
```

The build downloads the [pinned Orlog source](https://github.com/mrrasmussendk/Orlog/tree/92eef967de11c67ac36ea829c96e5ba78ddf2e26)
and Python dependencies. The container runs offline with a temporary workspace,
a throwaway vault key and synthetic records. Each run generates new citation IDs.
Look for `owner-may ... standard ... open` and
`reassessment-june ... critical_or_important ... quiet`, followed by `PASS`.

### Capture both views

The demo intentionally writes the correction **before** asking the May question.
Omitting the knowledge cutoff would let June's update change the May answer.

```mermaid
sequenceDiagram
    participant R as Risk register
    participant O as Orlog
    participant A as Capture adapter
    participant E as Frozen events
    R->>O: Standard effective April, recorded April
    R->>O: Critical effective April, recorded June
    A->>O: April classification known by May 1
    O-->>A: Standard and April citation
    A->>E: Save owner-may
    A->>O: April classification known by June 1
    O-->>A: Critical and June citation
    A->>E: Save reassessment-june linked to owner-may
```

The adapter uses the event's `occurred` for Orlog's `as_of` and `available` for
`known_as_of`. Both are UTC. Each query uses an exact entity and attribute,
one tenant-bound workspace and one source citation. The demo closes Orlog
before replay. The snapshots travel through JSON and stay in memory.

### Replay without Orlog

```mermaid
sequenceDiagram
    participant B as Backtest
    participant S as D39
    participant R as Review queue
    B->>S: Replay May snapshot
    S->>R: Open mismatch with April citation
    B->>S: Replay linked June snapshot
    alt Verified match
        S-->>B: Quiet, retain the May finding
    else Missing or invalid evidence
        S->>R: Uncertain review, no detection credit
    end
```

Run the same scenario using [fixed fixture IDs](fixtures/events.jsonl) in Python
3.10+ without installing Orlog.

```sh
python -m pip install '.[yaml]'
# Public fixture key for this command only. Never use for live events.
BUSINESS_SENSORS_HMAC_KEY=0101010101010101010101010101010101010101010101010101010101010101 sensors backtest examples/temporal --cutoff 1777593600
BUSINESS_SENSORS_HMAC_KEY=0101010101010101010101010101010101010101010101010101010101010101 sensors backtest examples/temporal --cutoff 1780272000
```

May returns one open finding. June includes the full history, one open and one
quiet. A quiet result means this check found no mismatch. Closing a case is a
separate workflow. These two observations demonstrate timing, not accuracy
against a labeled population.

## Why use Orlog if we already have a database?

**Keep your database if it already preserves both timelines and provenance.**
Orlog provides a reusable way to reconstruct a claim and return a citation or
abstain. Its verification checks the recorded evidence. An incorrect register
entry can still be faithfully verified.

| Capability | Current row only | Versioned SQL with two clocks | Orlog |
|---|---|---|---|
| Read the current classification | Yes | Yes | Yes |
| Reconstruct April as known in May after June's correction | No | Yes | Yes |
| Produce evidence and reject ambiguous claims | Needs retained history | Implement with constraints, queries and source IDs | Built-in claim verification and abstention |
| Operational trade-off | Simple | Existing database operations and access controls | Extra workspace, key management and ingestion |

For this small scenario a versioned table can select the right revision using
a query like this. Keep every correction as a separate row and use an immutable
source ID. The example assumes each revision has an explicit independent
validity interval and a unique pair of start and recording times per key.

```sql
SELECT value, source_id, valid_from, valid_to, recorded_at
FROM assessment_revision
WHERE tenant = :tenant AND entity = :entity AND attribute = :attribute
  AND valid_from <= :occurred
  AND (valid_to IS NULL OR :occurred < valid_to)
  AND recorded_at <= :available
ORDER BY valid_from DESC, recorded_at DESC
LIMIT 1
```

Do not overwrite an older row's validity using later knowledge. If your system
retracts facts or replaces entire timelines, reconstruct the visible revisions
first using its transaction history. Handle conflicts explicitly.

## Connect a real register

1. Give each supplier agreement and function a stable key. The demo uses
   `supplier:pdf` for a single agreement and function. Bind each tenant to its own
   trusted workspace. Keep credentials and routing outside [the YAML](sensor.yaml).
2. Ingest approved register changes with their effective and actual recording
   times. Reconstructing history needs the original recording times. Never invent
   them from effective dates. On the owner event, use the code below.
3. Persist the returned event in your protected event store before replay.
   On correction, your integration finds affected observations and creates a new
   ID with the original effective time, new availability and a link to the original.
   The demo supplies both events explicitly. It does not watch a live register.

```python
from business_sensors.connectors.orlog import OrlogFacts
from business_sensors.core.temporal import capture

provider = OrlogFacts.from_runtime("demo-bank", tenant_runtime)
snapshot = capture(owner_event, "classification", provider)
```

The optional runtime requires Python 3.11+ and the Orlog revision pinned in
[Dockerfile.temporal](../../Dockerfile.temporal). The bundle imports it only
when creating the adapter. To use your database instead, implement
[TemporalFactProvider.read](../../src/business_sensors/core/temporal.py).
Return a scoped `Fact(value, citation, valid_from, recorded_at, valid_to)`
in epoch seconds or raise `Unavailable` with a safe reason. Use `FixtureFacts`
for isolated tests. The HMAC binds the event and evidence. See [key configuration](../../README.md#evidence-keys).

Orlog's current workspace is designed for a single writer. Its recall path
can scan the workspace. Measure the cost before putting it on a busy stream.
Keep high-volume telemetry in the existing event pipeline.
