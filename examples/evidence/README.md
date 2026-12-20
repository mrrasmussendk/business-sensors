# Did Payments pass its recovery test?

The June report says **passed** and cites drill R2. The bank's drill register
lists R1 and R2, but the export only contains January's R1. Should a reviewer
trust the report? Restore the missing row and R2 says **failed**.

This synthetic DORA example checks one structured claim. A human or an agent
could have written it. The check needs no model and makes no compliance ruling.

## Run the demo

From the repository root with Docker Compose v2, run

```sh
docker compose -f compose.evidence.yaml up --build --exit-code-from report
```

Look for **Independent drill alert R2** first. Operations receives that alert
even if the report cannot be checked. The same report then runs four times
with distinct event IDs. Each check saves a receipt.

| What changes | Reason | What the report sensor does |
|---|---|---|
| R2 is missing from the export | INCOMPLETE_HISTORY | Ask for the missing evidence |
| R2 becomes visible and says failed | UNSUPPORTED | Flag the contradiction |
| Someone overwrites R2 with passed | SUPPORTED | Stay quiet on the fresh check |
| The reader points at an unreachable server | SOURCE_UNAVAILABLE | Request review |

A quiet check does not retract the drill alert. The inventory compares IDs and
recording times. An edit that leaves both unchanged can fool a fresh read.
**Keep the original receipt ID with the report**, separately from the ledger.

```mermaid
sequenceDiagram
    participant B as Bank systems
    participant S as Business Sensors
    participant O as Orlog
    participant P as PostgreSQL
    B->>S: Drill R2 failed
    S-->>B: Alert Operations
    B->>S: Report claims R2 passed
    S->>O: Check Payments at the June cutoff
    O->>P: Read watermark, inventory and results together
    alt R2 missing
        P-->>O: Two expected, one returned
        O-->>S: Abstain with receipt
        S-->>B: Request evidence
    else R2 restored
        P-->>O: R2 failed
        O-->>S: Reject with receipt
        S-->>B: Flag the report
    end
```

## Audit the decision after shutdown

Copy the complete `sha256:...` after `Original receipt`. Paste it when prompted.
The replay container has no network or credentials and mounts the ledger read-only.

```sh
docker compose -f compose.evidence.yaml down
printf 'Original receipt? '
read -r RECEIPT
docker compose -f compose.evidence.yaml run --build --rm replay "$RECEIPT"
```

Expect `Evidence R2 failed` and `Replay REJECTED UNSUPPORTED`.

```mermaid
sequenceDiagram
    participant R as Reviewer
    participant O as Orlog
    participant L as Saved ledger
    R->>O: Original receipt and tenant
    O->>L: Verify chain and locate snapshot
    L-->>O: Original claim, rows and decision
    O->>O: Recompute and compare
    O-->>R: R2 failed, original rejection reproduced
```

The source database is disposable. The volume survives `down`. Use
`docker compose -f compose.evidence.yaml down -v` only when ready to delete
the demo receipts.

## Connect a real register

1. Have the drill scheduler publish an independent inventory of expected
   revisions. Map backup platform results to the same IDs and original recording
   times. See [the three SQL relations](source.sql). Advance the coverage
   watermark only after reconciliation. If both feeds miss R2, the check cannot
   discover it.
2. Install Business Sensors with `python -m pip install '.[yaml]'` and the
   pinned Orlog PostgreSQL extra from [Dockerfile.evidence](../../Dockerfile.evidence)
   on Python 3.11+. Configure one SELECT-only reader and one serialized ledger
   writer per tenant. The demo writer and passwords are for synthetic data only.
3. At trusted ingestion, map an authenticated report to a claim. Use UTC epoch
   seconds for the report's effective time and when it became known. The example
   uses June 1 for both. Supply a separate event for each correction.

```python
import os
from pathlib import Path
from business_sensors import Event, Runtime, load_sensors
from business_sensors.connectors.evidence import PostgresClaims

reader = PostgresClaims("demo-bank", os.environ["READER_DSN"], Path("payments.jsonl"))
claim = Event("draft-42", "recovery.claim", "demo-bank", "service:payments",
              1780272000, 1780272000,
              {"attribute": "restore_test", "value": "passed", "citation": "R2"})
captured = reader.capture(claim)
print(captured.data["evidence"])
with Runtime(load_sensors(Path("examples/claims"))) as host:
    host.ingest(captured)
    print(host.pending())
```

The [existing YAML](../claims/sensor.yaml) routes the sealed event. Persist it
for backtesting, including quiet results. Only accept captures from a trusted
producer. The HMAC covers the event and receipt. See [key configuration](../../README.md#evidence-keys).
If Orlog is absent or the ledger cannot be written, expect uncertain review
without a receipt. Protect the plaintext ledger and keep the software revision
for replay. The hash chain detects edits with an independently retained ID.
It cannot prevent deletion.

CI runs `sh examples/evidence/check.sh` in a disposable Compose project and removes its test volume after offline replay.
