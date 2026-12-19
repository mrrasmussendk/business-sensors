# Contributing

Start with a small sensor and a synthetic event fixture explaining the expected behavior. Include cases where the sensor should stay quiet. Document any changes to event ordering, evidence scope, replay identity or findings.

Run `python -m unittest discover -s tests -v` and `python demo.py`. Keep tests offline, deterministic and free of private data. Use a new sensor version when changing its behavior. Include a migration plan for persistent data changes.

Submit focused patches with a description of the behavior and test results. Contributions are licensed under the project's MIT license. Report sensitive issues privately to the repository maintainer.

## C-Lean pull request check

CI builds [C-Lean](https://github.com/mrrasmussendk/C-lean) at the revision
pinned in [gate.yml](.github/workflows/gate.yml). Use Python 3.13 and the
.NET 10 SDK to reproduce this source build from the repository root.
Use a sibling checkout so the gate scans only Business Sensors.

```sh
git clone https://github.com/mrrasmussendk/C-lean.git ../C-lean
git -C ../C-lean checkout 8fa42fc7ab0f90f1afcdf98e1575381418d199ec
dotnet build ../C-lean/core/src/Gate -c Release
export PATH="$PWD/../C-lean/core/bin:$PWD/../C-lean/packages/python/bin:$PATH"
python -m pip install 'setuptools>=77' wheel 'PyYAML>=6,<7' 'jsonschema>=4.18,<5'
export PYTHONPATH="$PWD/../C-lean/packages/python"
gate doctor
gate policy check
```

The source launcher is called `gate`. It runs the same CLI as `c-lean`.
Use a feature branch. Before implementation, run `gate change new my-change`,
fill in the generated record and commit that file alone. Include any planned
dependency changes and edits to existing tests. Then implement the change.

```sh
gate check --file packs/dora/customer_impact/sensor.py
git fetch origin main
gate check --base origin/main
```

The file check gives quick feedback. The full check compares the PR head
with the base, including architecture, test execution and mutation analysis.
Keep the record commit intact in the PR. Comparing HEAD to itself has no
change record and fails C1. The inherited findings in the initial baseline
remain visible. Review new findings and keep the baseline under owner control.
The broker and Docker workflows exercise integrations separately.

The runtime calls injected models and sensors in examples during tests. This
explains the runtime edge from business_sensors to examples. Keep imports
one-way so the library can still be installed without the example package.
When changing the architecture, declare the model alongside the record in
the first commit, before any implementation.
