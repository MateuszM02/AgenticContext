#!/usr/bin/env python3
"""Unit tests for agentic.impact and `agentic-context impact`."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.impact import analyze_impact  # noqa: E402


class TestImpact(unittest.TestCase):
    def test_usage_importers_and_monkeypatches(self) -> None:
        rep = analyze_impact(REPO, ["agentic/usage.py"])
        self.assertIn("scripts/test_usage.py", rep["importers"])
        self.assertIn("usage", rep["ci_buckets"])
        self.assertTrue(any("usage" in m["target"] for m in rep["monkeypatches"]))

    def test_frozen_test_path_ref(self) -> None:
        rep = analyze_impact(REPO, [".github/workflows/ci.yml"])
        self.assertIn("scripts/verify_10_15.py", rep["frozen_test_refs"])
        self.assertIn("ecosystem", rep["ci_buckets"])

    def test_cli_json(self) -> None:
        res = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "impact", "agentic/usage.py", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["targets"], ["agentic/usage.py"])
        self.assertIn("scripts/test_usage.py", data["test_refs"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
