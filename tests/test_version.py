"""VERSION file and `python3 -m src.cli version`.

The version lives in one place (VERSION at the repo root); the CLI just
reads it. pyproject.toml carries the same number; CONTRIBUTING.md says to
bump all three together with the CHANGELOG.
"""
import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")


class VersionTest(unittest.TestCase):
    def test_version_file_is_semver(self):
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as fh:
            version = fh.read().strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")

    def test_cli_version_matches_file(self):
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as fh:
            expected = fh.read().strip()
        out = subprocess.run(
            [sys.executable, "-m", "src.cli", "version"],
            cwd=os.path.abspath(ROOT), capture_output=True,
            text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["version"], expected)

    def test_pyproject_version_matches_file(self):
        with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as fh:
            expected = fh.read().strip()
        with open(os.path.join(ROOT, "pyproject.toml"),
                  encoding="utf-8") as fh:
            text = fh.read()
        m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
        self.assertIsNotNone(m, "pyproject.toml has no version")
        self.assertEqual(m.group(1), expected)


if __name__ == "__main__":
    unittest.main()
