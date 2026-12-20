"""Check the framework boundary independently of the bundled extensions."""
import ast
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FRAMEWORK = ROOT / "src" / "business_sensors"


class Distribution(unittest.TestCase):
    def test_no_static_example_or_provider_imports(self):
        forbidden = {"examples", "packs", "business_sensors_dora", "business_sensors_openlore"}
        for path in FRAMEWORK.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names = [a.name for node in ast.walk(tree) if isinstance(node, ast.Import) for a in node.names]
            names.extend(node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                         and not node.level and node.module)
            self.assertFalse(forbidden.intersection(name.split(".")[0] for name in names), path)

    def test_runtime_with_only_the_framework_on_the_path(self):
        script = """
import sys
sys.path.insert(0, sys.argv[1])
from business_sensors import Event, Finding, Runtime, sensor
@sensor('monitor', 'usage.changed')
def observe(event, context):
    return Finding('usage', 1, event.entity)
with Runtime([observe]) as host:
    host.ingest(Event('1', 'usage.changed', 'tenant', 'account', 1, 1, {}))
    print(host.pending()[0]['summary'])
"""
        with tempfile.TemporaryDirectory() as work:
            result = subprocess.run([sys.executable, "-I", "-S", "-c", script, str(FRAMEWORK.parent)],
                                    cwd=work, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "account")
