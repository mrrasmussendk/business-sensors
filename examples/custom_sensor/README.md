# Add an extension from another Python project

For simple rules, use `sensors new` and edit the YAML. This standalone
distribution demonstrates how a team can introduce its own YAML vocabulary.
The warehouse wants to open a finding below a configurable stock threshold.

From the Business Sensors checkout, use an isolated virtual environment.

```sh
python -m pip install '.[yaml]' ./examples/custom_sensor
cd examples/custom_sensor
python -m unittest -v test_stock
sensors validate stock_alert
sensors simulate stock_alert
sensors backtest stock_alert
sensors run stock_alert --database stock.db < stock_alert/fixtures/events.jsonl
```

Ten items is quiet. Nine opens a reorder finding. Repeat the last command
with the same database to check deduplication.

The package declares the `business_sensors.extensions` entry point in
[pyproject.toml](pyproject.toml). Its [registration function](stock_alert/__init__.py)
pairs an API name with a schema and a function that returns a Sensor. Ship it
with `python -m pip wheel --no-deps .` and install the wheel in a trusted worker
environment. Run `sensors simulate warehouse/stock` outside the checkout. The YAML, schema and example events travel with it.

**Trust boundary.** Installed providers run Python code when the default registry
is built. Only install reviewed distributions. A YAML document can select a
registered API but cannot nominate a Python import. A host that needs a restricted
allowlist can create a `Registry()`, call only trusted registration functions,
and use `load_sensor(path, registry=registry)`. Duplicate APIs are rejected.
