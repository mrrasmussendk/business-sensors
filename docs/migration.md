# Upgrading from 0.2 to 0.3

Use a fresh checkout and virtual environment. Packaging now uses `src/`.
Run `python -m pip install '.[yaml]'` before tests. For development, use
`python -m pip install -e '.[yaml]'` so local edits are visible.

| Previous YAML | New path from the checkout | Docker service |
| --- | --- | --- |
| packs/dora/d11.yaml | packs/dora/recurring_incidents/sensor.yaml | d11 |
| packs/dora/d37.yaml | packs/dora/recovery_testing/sensor.yaml | d37 |
| packs/dora/d39.yaml | packs/dora/supplier_drift/sensor.yaml | d39 or signals |
| packs/dora/impact.yaml | packs/dora/customer_impact/sensor.yaml | impact |

The original API IDs, event contracts, public runtime imports, sensor names
and versions stay the same. Update file paths in scripts. Internal DORA
compilers moved to `business_sensors_dora.<case>.sensor` in the installed
distribution. The four compiler registrations live in the [DORA provider](../packs/dora/__init__.py).
The framework loads trusted installed providers via Python entry points.

Run `docker compose up --build --exit-code-from impact impact` for customer
impact. Substitute the desired service in both positions. The default
`docker compose up --build --exit-code-from poc` runs the retention demo.
Clean up with `docker compose --profile dora down -v`.

## Offline fixtures

Short names such as `dora/customer_impact` resolve to a local path, then
a checkout under `packs/`, then the installed provider's offline fixtures. A path to another project works from any directory.
The simulation reads `fixtures/events.jsonl` and optional recorded answers in
`fixtures/answers.json`. The quick impact fixture uses four example employers.
Run the Docker demo to compare all three 300-message scenarios.

```sh
sensors backtest dora/customer_impact --events packs/dora/customer_impact/fixtures/events.jsonl
sensors backtest examples/sensors/retention.yaml --events examples/events.jsonl --records examples/answers.json --population examples/population.json
```

Events are replayed in availability order. Supply the original model ID with
`--model-id` when needed. Missing recorded judgments follow the sensor's
uncertainty policy. A population file contains tenant, entity and a mature
boolean outcome for each case. The metrics count a finding as a positive,
including reviews, so choose an outcome that matches the question.

## Building your own

Start with `sensors new my_sensor`. Use the declarative API for ordinary rules.
For domain-specific logic see the [independently packaged example](../examples/custom_sensor/README.md).
Keep credentials and customer records out of fixtures.
