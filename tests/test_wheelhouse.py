"""Exercise pip's offline resolver with two synthetic pure-Python wheels."""
import base64
from contextlib import redirect_stdout
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from freshstart import cli


def make_wheel(directory, name, source, requires=""):
    dist = f"{name}-1.0.dist-info"
    metadata = f"Metadata-Version: 2.1\nName: {name.replace('_', '-')}\nVersion: 1.0\n"
    if requires:
        metadata += f"Requires-Dist: {requires}\n"
    files = {
        f"{name}.py": source.encode(),
        f"{dist}/METADATA": (metadata + "\n").encode(),
        f"{dist}/WHEEL": b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    path = directory / f"{name}-1.0-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as wheel:
        record = io.StringIO(newline="")
        writer = csv.writer(record, lineterminator="\n")
        for member, data in files.items():
            wheel.writestr(member, data)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
            writer.writerow([member, "sha256=" + digest, len(data)])
        writer.writerow([f"{dist}/RECORD", "", ""])
        wheel.writestr(f"{dist}/RECORD", record.getvalue())
    return path


class WheelhouseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.wheelhouse = root / "wheelhouse"
        self.wheelhouse.mkdir()
        self.consumer = make_wheel(root, "fs_consumer", "from fs_helper import greet\ngreet()\n",
                                   requires="fs-helper==1.0")

    def run_consumer(self, expected):
        execute = cli.execute

        def offline_execute(report, phase, argv, cwd, env, timeout):
            if phase == "install":
                # Check before starting real pip, even if a future change drops --no-index.
                self.assertIn("--no-index", argv)
                self.assertEqual(env["PIP_CONFIG_FILE"], os.devnull)
            return execute(report, phase, argv, cwd, env, timeout)

        output = io.StringIO()
        with patch.object(cli, "execute", offline_execute), redirect_stdout(output):
            code = cli.main([str(self.consumer), "--run", "--wheelhouse", str(self.wheelhouse),
                             "--import", "fs_consumer", "--json"])
        self.assertEqual(code, expected, output.getvalue())
        return {c["phase"]: c for c in json.loads(output.getvalue())["checks"]}

    def test_missing_dependency_stops_at_install(self):
        checks = self.run_consumer(1)
        self.assertEqual(checks["venv"]["status"], "pass")
        self.assertEqual(checks["install"]["status"], "fail")
        self.assertIn("local dependency wheels", checks["install"]["hint"])
        self.assertIn("--wheelhouse", checks["install"]["hint"])
        self.assertNotIn("dependencies", checks)
        self.assertNotIn("import fs_consumer", checks)

    def test_local_dependency_allows_consumer_import(self):
        make_wheel(self.wheelhouse, "fs_helper", "def greet():\n    return 'hello'\n")
        checks = self.run_consumer(0)
        for phase in ("venv", "install", "dependencies", "import fs_consumer"):
            self.assertEqual(checks[phase]["status"], "pass", phase)
