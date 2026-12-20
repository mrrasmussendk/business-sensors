# Evaluating sensors in v0.6

Run the [README comparison](../README.md#did-the-sensor-actually-detect-a-risk) from the repository root.
A payment timeout may hide a completed transfer. Retrying it can pay twice.
The synthetic roster marks this one change as risky. The candidate uses a model ID
with no saved answers to demonstrate a failure, not to benchmark model quality.

| Same change at the same cutoff | Recorded baseline | Missing answers |
|---|---:|---:|
| Reviews sent | 1 | 1 |
| Uncertain reviews | 0 | 1 |
| Detected risks | 1 | 0 |
| Missed risks | 0 | 1 |
| Precision | 100% | undefined |
| Recall | 100% | 0% |
| Model requests | 3 | 1 |
| Estimated cost at $0.001 per request | $0.003 | $0.001 |

Both runs make zero live calls. The candidate stops at the first unanswered request.
The smaller estimate reflects incomplete work.

## Compare two real versions

1. Export events including the evidence available at decision time. Use UTC epoch seconds. Freeze the same ordered input for both versions. Events with `available <= cutoff` participate, with ties in input order.
2. Build a separate [outcome roster](../examples/discovery_population.json) with one boolean per eligible tenant/entity pair for that window. Include silent entities. Wait until labels mature. Keep future outcomes out of the evidence.
3. Pass the second manifest to `--against`. Set `--events`, `--records`, `--model-id`, `--against-records` and `--against-model-id` for your exports. Each run uses fresh state. Changed versions, prompts or evidence need matching recordings.
4. Compare first detection times, missed positives, false positives, unanswered requests and reviewer load. Verify that both runs had comparable evidence before drawing conclusions.

Python callers can use `compare({"old": Variant(old, saved), "new": Variant(new, other)}, events, roster, cutoff)`.
Here the roster is a dictionary keyed by `(tenant, entity)`. Each variant accepts its own
`model_id` and `cost_per_call_micros`. The CLI uses one price for both. Zero is the
default price. Estimates count every investigation request, including unanswered
requests, and exclude token pricing, retries and provider charges.

### Reading a report

- **Workload** counts every emitted review including reminders. Suppression and raw unknowns are separate. A missing recording can lead to either an explicit uncertain review or a raw unknown, depending on the sensor.
- **Coverage** requires a roster. Each entity scores once, at its first non-uncertain finding. Precision divides true positives by detections. Recall divides them by all positives, including those never triggered. A missed positive that abstained is already a false negative. An unresolved negative earns no true-negative credit.
- **Uncertainty** appears in `unknown_entities` even if a later detection resolves it. `abstained_entities` counts only unresolved entities. A raw `unknown` withholds both rates because missing state may affect later decisions. Undefined rates are JSON `null`.
- **Review hits** include positive entities routed for help. They measure reach. Detection credit requires a sensor prediction. Human confirmation and legal classification remain separate.

## When a new lesson arrives

A mortgage team learns that an acknowledgement can be lost after a payout.
An open payment change proposes retrying a timeout. The two teams use different
words for the same danger.

```mermaid
sequenceDiagram
    participant K as Knowledge feed
    participant I as Integration
    participant S as Discovery sensor
    participant R as Reviewer
    K->>I: Lesson approved
    I->>I: Search open changes at approval time
    alt New relevant lesson
        I->>S: Linked revision and frozen shortlist
        S->>S: Check evidence and quotes
        alt Gap or insufficient evidence
            S->>R: Detection or uncertain review
        else Consistent
            S-->>I: Quiet
        end
    else Already considered or unrelated
        I->>I: Keep original decision
    end
```

Run this from the checkout with the YAML bundle installed. The tiny concept
function substitutes for your own versioned encoder. It maps terms across teams
without mapping lessons to rules. The example deliberately omits model answers.

```python
import json
from dataclasses import replace
from pathlib import Path
from business_sensors import Event, Runtime, load_sensor
from business_sensors_dora.discovery.index import LessonIndex

root = Path("packs/dora/discovery")
spec = load_sensor(root / "sensor.yaml")
raw = Event(**json.loads((root / "fixtures/changes.jsonl").read_text().splitlines()[0]))
catalog = json.loads((root / "knowledge/catalog.json").read_text())
approval = replace(raw, type="lesson.approved", id="approval", available=raw.available + 1,
                   data={"lesson_id": "INC-2045", "version": "1"})

def concepts(text):
    return ["duplicate"] if "timeout" in text or "acknowledgement" in text else []

index = LessonIndex(spec, catalog, approval, concepts)
linked, = index.reassess([raw])
with Runtime([spec]) as host:
    review, = host.ingest(linked)
    print(review["uncertain"], review["details"]["lineage"])
```

In production, subscribe to approvals in your integration. Supply the authorized
catalog as it existed then and the latest revisions still open at that instant,
in batches of up to 100. Persist linked events for replay. The original revision
stays intact. Reusing an approval with the same revision produces the same event ID.
Use immutable approvals and versioned exports to keep the contents stable.

For a new change use `index = LessonIndex(spec, catalog, raw, concepts)` and
`spec.capture(raw, index.search(raw))`. The in-memory index uses words, direct
service dependencies and optional concept IDs. It filters by tenant, approval
and validity before searching. At most 32 documents reach capture. Empty or
oversized evidence (over 24,000 bytes) routes to review. A shortlist can miss
lessons. Test retrieval separately on representative changes. The framework
does not supply a production encoder, authorization layer or open-change database.

## Installation and contract

Choose one layout in a fresh environment. The root bundle includes all packs.
For separate distributions install only the parts you use from this checkout.

```sh
python -m pip install './src[yaml]'
python -m pip install ./packs/dora
# Optional HTTP knowledge provider
python -m pip install ./packs/openlore
```

The [sensors/v1 contract](../YAML.md) covers the generic YAML rule. DORA registers
its own versioned APIs via the `business_sensors.extensions` entry point.
Change the sensor version when behavior changes. Use a new API version for
breaking manifest changes.

Input events carry id, type, tenant, entity, occurred, available and a data object.
Python sensors return `None` for quiet, raise `Unavailable` for unknown or emit
`Finding(issue, severity, summary, uncertain=True)` for a review without a prediction.
Omitting the flag retains positive detection semantics. YAML judges may declare
`uncertain_labels`. Severity controls urgency independently. A detection following
an uncertain alert escalates immediately even during cooldown.

Older stored alerts lack the flag and retain legacy suppression behavior.
Rebuild historical scores from frozen events and recordings in fresh state.
Do not infer certainty from old severities.
