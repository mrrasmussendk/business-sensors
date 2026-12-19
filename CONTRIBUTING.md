# Contributing

Start with a small sensor and a synthetic event fixture explaining the expected behavior. Include cases where the sensor should stay quiet. Document any changes to event ordering, evidence scope, replay identity or findings.

Run `python -m unittest discover -s tests -v` and `python demo.py`. Keep tests offline, deterministic and free of private data. Use a new sensor version when changing its behavior. Include a migration plan for persistent data changes.

Submit focused patches with a description of the behavior and test results. Contributions are licensed under the project's MIT license. Report sensitive issues privately to the repository maintainer.
