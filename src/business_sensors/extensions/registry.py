"""Trusted Python plugins register schemas and compilers. YAML selects only an API."""
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class Extension:
    schema: Path
    compile: Callable


class Registry:
    def __init__(self):
        self._apis = {}
        self._packs = {}

    def add_pack(self, name, directory):
        root = Path(directory)
        if name in self._packs or not (root / "sensor.yaml").is_file():
            raise ValueError(f"Duplicate or invalid pack: {name}")
        self._packs[name] = root

    def locate(self, name):
        if name in self._packs:
            return self._packs[name]
        return Path(name)

    def register(self, api: str, schema, compiler):
        if not isinstance(api, str) or not api.strip() or not callable(compiler):
            raise ValueError("Expected an API name and compiler")
        if api in self._apis:
            raise ValueError(f"Duplicate sensor API: {api}")
        self._apis[api] = Extension(Path(schema), compiler)

    def resolve(self, api):
        if not isinstance(api, str) or api not in self._apis:
            raise ValueError(f"Unknown sensor API: {api}")
        return self._apis[api]


def installed_registry():
    from .declarative import _compile
    registry = Registry()
    registry.register("sensors/v1", Path(__file__).with_name("sensor.schema.json"), _compile)
    providers = entry_points(group="business_sensors.extensions")
    for provider in sorted(providers, key=lambda p: (p.name, p.value)):
        provider.load()(registry)
    return registry
