"""Keep source-checkout demonstrations out of the installable DORA extension."""
from setuptools import setup
from setuptools.command.build_py import build_py

CHECKOUT_ONLY = {
    "business_sensors_dora.demo_support",
    "business_sensors_dora.customer_impact.demo",
    "business_sensors_dora.recovery_testing.demo",
    "business_sensors_dora.recurring_incidents.demo",
    "business_sensors_dora.supplier_drift.demo",
    "business_sensors_dora.supplier_drift.supplier_context",
}


class BuildPackages(build_py):
    def find_package_modules(self, package: str, package_dir: str):
        modules = super().find_package_modules(package, package_dir)
        return [item for item in modules if f"{package}.{item[1]}" not in CHECKOUT_ONLY]


setup(cmdclass={"build_py": BuildPackages})
