"""A separate distribution demonstrating a trusted sensor compiler."""
from pathlib import Path

from business_sensors import Registry, Finding, Unavailable, sensor


def register(registry: Registry):
    registry.add_pack("warehouse/stock", Path(__file__).parent)
    registry.register("warehouse/stock-v1", Path(__file__).with_name("schema.json"), compile_stock)


def compile_stock(doc):
    @sensor(doc["name"], "inventory.counted", cooldown=0)
    def observe(event, ctx):
        count = event.data.get("available")
        if type(count) is not int or count < 0:
            raise Unavailable("Expected a non-negative stock count")
        if count < doc["minimum"]:
            return Finding("reorder", 1, "Stock is below the reorder point.")

    return observe
