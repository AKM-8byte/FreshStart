from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_wheels", ROOT / "demo" / "make_wheels.py")
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


class TestFreshStart(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.good = demo.make_wheel(self.root)
        self.bad = demo.make_wheel(self.root, broken=True)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "freshstart", *map(str, args)],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)

    def test_static_does_not_import(self):
        response = self.cli(self.bad, "--json")
        self.assertEqual(response.returncode, 0, response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["mode"], "inspect")
        self.assertEqual(report["checks"][-1]["status"], "skip")

    def test_run_requires_explicit_permission(self):
        response = self.cli(self.good, "--import", "freshstart_demo")
        self.assertEqual(response.returncode, 2)
        self.assertIn("require explicit --run", response.stderr)

    def test_good_install_and_import(self):
        response = self.cli(self.good, "--run", "--import", "freshstart_demo", "--json")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        phases = {c["phase"]: c["status"] for c in json.loads(response.stdout)["checks"]}
        self.assertEqual(phases["venv"], "pass")
        self.assertEqual(phases["install"], "pass")
        self.assertEqual(phases["import freshstart_demo"], "pass")

    def test_bad_install_succeeds_but_consumer_import_fails(self):
        response = self.cli(self.bad, "--run", "--import", "freshstart_demo", "--json")
        self.assertEqual(response.returncode, 1, response.stdout + response.stderr)
        phases = {c["phase"]: c["status"] for c in json.loads(response.stdout)["checks"]}
        self.assertEqual(phases["install"], "pass")
        self.assertEqual(phases["import freshstart_demo"], "fail")
        self.assertIn("ModuleNotFoundError", response.stdout)

    def test_tampered_record_hash_detected(self):
        path = self.root / "tampered-1.0-py3-none-any.whl"
        with zipfile.ZipFile(self.good) as source, zipfile.ZipFile(path, "w") as target:
            for name in source.namelist():
                data = source.read(name)
                if name.endswith("/__init__.py"):
                    data = b"x" + data[1:]
                target.writestr(name, data)
        response = self.cli(path, "--json")
        self.assertEqual(response.returncode, 1)
        self.assertIn("RECORD hash mismatch", response.stdout)

    def test_record_size_mismatch_detected(self):
        path = self.root / "tampered_size-1.0-py3-none-any.whl"
        with zipfile.ZipFile(self.good) as source, zipfile.ZipFile(path, "w") as target:
            for name in source.namelist():
                data = source.read(name)
                if name.endswith("/__init__.py"):
                    data += b"x"
                target.writestr(name, data)
        response = self.cli(path, "--json")
        self.assertEqual(response.returncode, 1)
        self.assertIn("RECORD size mismatch", response.stdout)

    def test_compare_reports_removed_file_and_console_script_without_running(self):
        response = self.cli(self.bad, "--compare", self.good, "--json")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["comparison"]["removed_files"], ["freshstart_demo/core.py"])
        self.assertEqual(report["comparison"]["removed_entrypoints"], ["freshstart-demo"])
        self.assertEqual(report["checks"][-1]["status"], "skip")

    def test_compare_metadata_only_target_change(self):
        candidate = demo.make_wheel(self.root, version="0.3.0", target="freshstart_demo.core:greet")
        args = (candidate, "--compare", self.good, "--fail-on-removed-entrypoints")
        response = self.cli(*args, "--json")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        report = json.loads(response.stdout)
        comparison = report["comparison"]
        self.assertEqual(comparison["changed_entrypoints"], [{
            "name": "freshstart-demo", "previous_target": "freshstart_demo.core:main",
            "current_target": "freshstart_demo.core:greet",
        }])
        for field in ("added_files", "removed_files", "changed_files",
                      "added_entrypoints", "removed_entrypoints"):
            self.assertEqual(comparison[field], [])
        self.assertEqual(report["mode"], "inspect")
        human = self.cli(*args)
        self.assertEqual(human.returncode, 0)
        self.assertIn("WARN", human.stdout)
        self.assertIn("freshstart-demo: freshstart_demo.core:main -> freshstart_demo.core:greet",
                      human.stdout)

    def test_compare_unchanged_entrypoint_target(self):
        candidate = demo.make_wheel(self.root, version="0.3.0")
        response = self.cli(candidate, "--compare", self.good, "--json")
        self.assertEqual(response.returncode, 0, response.stderr)
        report = json.loads(response.stdout)
        self.assertEqual(report["comparison"]["changed_entrypoints"], [])
        self.assertNotIn("entrypoint_targets", report)
        self.assertFalse(any(check["status"] == "warn" for check in report["checks"]))

    def test_compare_strict_fails_on_removed_script(self):
        response = self.cli(self.bad, "--compare", self.good, "--fail-on-removed-entrypoints")
        self.assertEqual(response.returncode, 1)
        self.assertIn("removed entrypoints: freshstart-demo", response.stdout)

    def test_demo_console_script_runs_from_installed_wheel(self):
        response = self.cli(self.good, "--run", "--entrypoint", "freshstart-demo")
        self.assertEqual(response.returncode, 0, response.stdout + response.stderr)
        self.assertIn("entrypoint freshstart-demo: exit 0", response.stdout)

    def test_undeclared_entrypoint_rejected(self):
        response = self.cli(self.good, "--run", "--entrypoint", "python", "--json")
        self.assertEqual(response.returncode, 1)
        self.assertIn("not declared in target wheel console_scripts", response.stdout)

    def test_unsafe_archive_rejected(self):
        path = self.root / "unsafe-1.0-py3-none-any.whl"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("../escaped", "data")
        response = self.cli(path, "--json")
        self.assertEqual(response.returncode, 1)
        self.assertIn("unsafe archive path", response.stdout)

    def test_missing_record_file_rejected(self):
        path = self.root / "norecord-1.0-py3-none-any.whl"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("norecord-1.0.dist-info/METADATA", "Name: norecord\nVersion: 1.0\n")
            z.writestr("norecord-1.0.dist-info/WHEEL", "Wheel-Version: 1.0\nTag: py3-none-any\n")
        response = self.cli(path)
        self.assertEqual(response.returncode, 1)
        self.assertIn("missing RECORD", response.stdout)


if __name__ == "__main__":
    unittest.main()
