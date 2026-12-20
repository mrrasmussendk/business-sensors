"""DORA extension provider. No dependency on demo code."""
from pathlib import Path
from business_sensors import Registry


def OpenLore(origin: str, path: str, token: str):
    """Import the optional adapter only for a connected demonstration."""
    try:
        from business_sensors_openlore import OpenLore as Reader
    except ModuleNotFoundError as exc:
        raise SystemExit("Install business-sensors-openlore to read a remote catalog") from exc
    return Reader(origin, path, token)


def register(registry: Registry):
    from .customer_impact import sensor as impact
    from .recurring_incidents import sensor as incidents
    from .recovery_testing import sensor as recovery
    from .recovery_testing import claims
    from .supplier_drift import sensor as supplier
    from .supplier_drift import temporal
    from .forgotten_lessons import sensor as lessons
    from .discovery import sensor as discovery

    for api, module in (("dora/impact-v1", impact), ("dora/d11-v1", incidents),
                        ("dora/lessons-v1", lessons),
                        ("dora/discovery-v1", discovery),
                        ("dora/d37-v1", recovery), ("dora/d39-v1", supplier)):
        folder = Path(module.__file__).parent
        registry.register(api, folder / "schema.json", module.compile_sensor)
        registry.add_pack(f"dora/{folder.name}", folder)
    registry.register("dora/d39-temporal-v1", Path(temporal.__file__).with_suffix(".schema.json"), temporal.compile_sensor)
    registry.register("dora/recovery-claim-v1", Path(claims.__file__).with_suffix(".schema.json"), claims.compile_sensor)
