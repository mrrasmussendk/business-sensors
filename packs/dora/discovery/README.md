# Dynamic discovery

**Who maps each new incident to a sensor?** Nobody needs to maintain a list of
incident IDs. The incident owner still has to publish a useful, approved lesson.
An export job keeps the [catalog](knowledge/catalog.json) current.

In this fictional bank, a payments change would retry transfers on timeout.
A mortgage incident describes a loan payout that succeeded despite a lost
acknowledgement. Different words, same risk of sending money twice.

| Step | What happens in the example |
|---|---|
| Intake | A Git webhook supplies the revision and proposed behaviour. The service inventory supplies the ledger dependency. |
| Code | Check scope, freeze five eligible lessons, then rank by shared words and service links. |
| Model selection | Consider all five, including the mortgage lesson with zero keyword overlap and no dependency link. |
| Model comparison | Check the proposal separately against the mortgage and ledger safeguards. |
| Code | Verify IDs and exact quotes, then combine the outcomes into one review. |

The supplied answers demonstrate the intended behavior. They do not measure
how well a particular live model finds related incidents.

## Connect real systems

1. **Incident management** exports approved summaries to `/catalog.json` in
   OpenLore. Each [named collection](sensor.yaml) is a JSON array. Include a stable
   ID, version, tenant, originating service, status, publication and expiry in UTC
   seconds and the safeguard text. Only one version of an ID can be active.
   Update this export when a lesson changes. The example ships a static export.
2. **Change intake** verifies webhook signatures, resolves tenant and affected
   service from trusted configuration, extracts proposed behaviour and adds
   direct dependencies from your CMDB. Map events to [this JSON Lines format](fixtures/changes.jsonl).
   Use a new ID per revision. Set `available` to the actual intake cutoff.
3. **Knowledge access** uses a token scoped to one tenant and documents that the
   review team and model may read. Keep secrets out of YAML. Cross-team matching
   requires permission to read those teams' summaries. The isolated Docker
   example allows anonymous reads of fictional data.
4. **Review delivery** sends the runtime outbox to the change owner, deduplicating
   by finding ID. Acknowledge only after delivery. A quiet result never approves a
   release. Webhook ingestion, CMDB lookup, export and ticket delivery are integration steps.

```mermaid
sequenceDiagram
    participant I as Intake
    participant K as Catalog
    participant A as Archive
    participant S as Sensor
    participant R as Reviewer
    I->>K: Read current export
    K-->>I: Versioned lessons
    I->>A: Save scoped event and digest
    A->>S: Deliver exact snapshot
    alt Verified contradiction
        S->>R: Gap with lesson and change quotes
    else Missing evidence or uncertain meaning
        S->>R: Manual review
    else All selected safeguards satisfied
        S-->>A: Quiet result
    end
```

## Run from the repository root

```sh
python -m pip install '.[yaml]'
sensors simulate dora/discovery
sensors backtest dora/discovery
```

For live intake, configure `OPENLORE_ORIGIN` with your HTTPS origin and
`OPENLORE_TOKEN` with a read-only token. The capture command writes frozen
events to stdout. Archive them before publishing to a broker. Use a fresh
destination for each capture.

```sh
python -m business_sensors_dora.discovery.demo --capture < changes.jsonl > frozen.jsonl
```

For live selection and comparison, configure `SENSOR_ENDPOINT` with an approved
chat-completions URL, `SENSOR_MODEL` with a versioned ID and `SENSOR_TOKEN` if
required. **All eligible summaries and the change text go to that endpoint.**

```sh
sensors run dora/discovery --database discovery.db --live --model-id "$SENSOR_MODEL" < frozen.jsonl
```

Other providers implement `read()` returning the same catalog object or raising
`Unavailable`. Call `spec.capture(event, provider)` on the sensor returned by
`load_sensor("packs/dora/discovery/sensor.yaml")`. For historical tests, save
`Runtime.recordings()`, the frozen events, model ID and sensor version. Pass
`--events`, `--records` and `--model-id` to `sensors backtest dora/discovery`.
Replay never reads the current catalog. A digest detects edits but cannot authenticate the publisher.

## Limits and failure handling

- The catalog is a bounded export. The OpenLore response must fit 65,536 bytes.
  Up to 32 eligible documents and 24,000 bytes of normalized evidence fit one
  review. Larger catalogs need an upstream retrieval service.
- A shared distinct word of four or more characters adds one point. A service
  or direct dependency match adds two. Rank orders the selector input. A zero
  score never excludes another team's lesson.
- One selection call plus up to three comparisons uses the same daily budget.
  The YAML limit applies to comparisons. Missing collections, duplicate active IDs,
  no matches, invented IDs, overflow or unavailable answers trigger review.
- A gap takes priority over uncertainty. Each selected result remains visible.
  Literal quote checks cannot establish whether the model understood the text
  or overlooked another lesson. Keep mandatory checks in the
  [fixed lesson pack](../forgotten_lessons/README.md) when coverage is required.

## Larger catalogs and approvals

[Try the indexed example](../../../docs/evaluation.md#when-a-new-lesson-arrives).
Use an authorized export to build a tenant-specific shortlist before capture.
The optional index preserves the existing snapshot limits. It does not expand
the HTTP provider's response limit or subscribe to an approval feed for you.
