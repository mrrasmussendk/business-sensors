# Did Payments really pass its recovery test?

A reporting agent writes **“Payments passed its latest restore test.”**
It cites a genuine May test. That test belongs to Cards.

The drill system and the report give us two different questions.

| Question | Who needs to know? | What answers it? |
|---|---|---|
| Did the restore fail? | Operations | The [drill rule](drill.yaml) checks the source result directly. |
| Does the citation support the claim? | Report owner | The [report rule](sensor.yaml) reads a frozen verification result. |

This DORA recovery example uses synthetic data. It demonstrates evidence checks,
not a legal determination. The reporting agent is simulated. No live LLM is needed.

## Run both cases

From the repository root with Docker Compose v2, run

```sh
docker compose -f compose.claims.yaml run --build --rm claims
```

The [Compose file](../../compose.claims.yaml) reuses the [pinned Orlog build](../../Dockerfile.temporal).
The image build needs network access. The container runs offline. It creates a
temporary workspace, writes the drills, checks four alternative drafts, then
repeats with a reader that raises a timeout. No credentials are required.

To run just the unavailable case in a separate image **without Orlog installed**, run

```sh
docker compose -f compose.claims.yaml run --build --rm outage
```

Both runs print `Independent drill alerts: ['R2']` before any verification.
The demo uses R1–R3 as readable labels for fresh Orlog event IDs.

| Drill | Service | Date | Recorded result |
|---|---|---|---|
| R1 | Payments | January 1 | Passed |
| R2 | Payments | May 1 | **Failed** |
| R3 | Cards | May 1 | Passed |

## With Orlog

```mermaid
sequenceDiagram
    participant D as Drill system
    participant S as Sensors
    participant O as Orlog
    participant A as Reporting agent
    participant R as Reviewers
    D->>S: Payments failed R2
    S->>R: Operations investigates R2
    D->>O: Store trusted drill facts
    A->>S: Payments passed, citing R3
    S->>O: Check the claim against R3
    O-->>S: UNSUPPORTED
    S->>R: Report owner checks the Cards citation
```

The report is dated June 1. Its claim concerns the **latest** restore result
for one service. The May record supersedes January's result for that question.
An assertion about January specifically would need a January effective time.

| June draft about Payments | Citation | Orlog verdict | Report rule |
|---|---|---|---|
| Passed | R1 | EXPIRED | Flag stale evidence |
| Passed | R3 | UNSUPPORTED | Flag wrong service |
| Passed | R2 | UNSUPPORTED | Flag contradicted result |
| Failed | R2 | VERIFIED | Stay quiet |

The four drafts are independent alternatives in one demonstration. The runtime
groups the three issues for Payments, so the first opens a finding and later
ones appear as reminders. A verified failure is an accurate report. The failed
drill still needs intervention.

## With Orlog unavailable

```mermaid
sequenceDiagram
    participant D as Drill system
    participant S as Sensors
    participant O as Orlog
    participant R as Reviewers
    D->>S: Payments failed R2
    S->>R: Operations investigates R2
    S->>O: Verify report citation
    O-->>S: Storage timeout
    S->>S: Freeze UNAVAILABLE
    S->>R: Ask report owner for evidence
```

| Outcome across four drafts | Available | Unavailable |
|---|---:|---:|
| Independent failed-drill alerts | 1 | 1 |
| Detected citation problems | 3 | 0 |
| Uncertain report reviews | 0 | 4 |
| Quiet report evaluations | 1 | 0 |

An outage is no evidence that the author was wrong. An unresolved citation
(`NOT_FOUND`) or invalid snapshot also goes to review. These reviews earn no
detection credit. A record that was not yet valid at the effective time
(`NOT_YET_VALID`) is a citation problem.

## Connect a reporting agent

1. Feed the original drill results into the deterministic rule. Separately
   ingest trusted drill facts into a workspace dedicated to the tenant.
   Give the agent the actual evidence IDs. Keep write access to the evidence
   store separate from the report author.
2. Ask the agent to emit one structured claim per event. Use an authenticated
   service key for `entity`. Supply `occurred` for the asserted point in time
   and `available` for the evidence cutoff. Do not let the agent set the verdict.
3. At the trusted boundary, call the verifier once and persist the captured
   event. Send that event to the report sensor. Use a new linked event for a
   later recheck so that the original decision remains reproducible.

```python
from business_sensors import Event
from business_sensors.connectors.claims import OrlogClaims
from business_sensors.core.claims import capture_claim

claim = Event("draft-42", "recovery.claim", "demo-bank", "service:payments",
              1780272000, 1780272000,
              {"attribute": "restore_test", "value": "passed", "citation": cards_test_id})
verifier = OrlogClaims("demo-bank", tenant_runtime.log.read_all)
snapshot = capture_claim(claim, verifier)
```

The example assumes a configured Orlog runtime and a real Cards citation.
[Heimdall](https://github.com/mrrasmussendk/Orlog/blob/92eef967de11c67ac36ea829c96e5ba78ddf2e26/src/orlog/heimdall.py)
checks the supplied citation against the record available at decision time.
The adapter filters late records before computing validity windows. A SQL
adapter can implement the same [ClaimVerifier](../../src/business_sensors/core/claims.py)
interface. Call `capture_claim(claim)` to route an unverified claim to review.

**Limits.** The check covers one structured fact and citation. It cannot
establish whether free text was faithfully extracted or the source was correct.
The HMAC covers the complete event and verdict. See [key configuration](../../README.md#evidence-keys).
The demo reads the tenant log per claim. For production, isolate the verifier
from the drill consumer and enforce a deadline in the provider or worker.
The sample handles raised timeouts and missing providers. It cannot interrupt
a call that hangs indefinitely. Rechecks and case closure belong to the integration.

## Replay the example without Docker or Orlog

```sh
python -m pip install '.[yaml]'
python -m examples.claims --outage
# Public fixture key for this command only. Never use for live events.
BUSINESS_SENSORS_HMAC_KEY=0101010101010101010101010101010101010101010101010101010101010101 sensors backtest examples/claims
```

Backtesting reads [fixed example snapshots](fixtures/events.jsonl) for the report
rule only. Expect three detection reviews and one quiet evaluation. The live
demo uses the actual Orlog verifier and generates fresh IDs.
