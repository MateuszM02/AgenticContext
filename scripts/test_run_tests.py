#!/usr/bin/env python3
"""Unit tests for the selective cross-OS test runner planner and CLI."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import run_tests  # noqa: E402


class TestPlanFromFiles(unittest.TestCase):
    def test_docs_only(self) -> None:
        plan = run_tests.plan_from_files(["README.md"])
        self.assertFalse(plan["run_matrix"])
        self.assertTrue(plan["run_docs"])
        self.assertFalse(plan["needs_node"])
        self.assertEqual(plan["buckets"], ["docs"])
        self.assertEqual(plan["matrix_buckets"], [])
        self.assertFalse(plan["full"])

    def test_usage_only(self) -> None:
        plan = run_tests.plan_from_files(["agentic/usage.py"])
        self.assertTrue(plan["run_matrix"])
        self.assertFalse(plan["needs_node"])
        self.assertEqual(plan["matrix_buckets"], ["usage", "modular"])
        self.assertNotIn("ecosystem", plan["buckets"])

    def test_hook_only(self) -> None:
        plan = run_tests.plan_from_files(["hooks/_scope_guard.py"])
        self.assertEqual(plan["matrix_buckets"], ["hooks"])
        self.assertFalse(plan["needs_node"])
        self.assertFalse(plan["run_docs"])

    def test_skill_change(self) -> None:
        plan = run_tests.plan_from_files([".rulesync/skills/feature-workflow/SKILL.md"])
        self.assertEqual(plan["matrix_buckets"], ["ecosystem"])
        self.assertTrue(plan["needs_node"])

    def test_installer_change(self) -> None:
        plan = run_tests.plan_from_files(["install.ps1"])
        self.assertEqual(plan["matrix_buckets"], ["installers"])
        self.assertTrue(plan["needs_node"])

    def test_full_triggers(self) -> None:
        for path in ("agentic/common.py", ".github/workflows/ci.yml", "package-lock.json"):
            with self.subTest(path=path):
                plan = run_tests.plan_from_files([path])
                self.assertTrue(plan["full"])
                self.assertEqual(plan["buckets"], list(run_tests.ALL_BUCKETS))
                self.assertTrue(plan["needs_node"])

    def test_unknown_file_fails_safe_to_full(self) -> None:
        plan = run_tests.plan_from_files(["new_script.py"])
        self.assertTrue(plan["full"])
        self.assertEqual(plan["buckets"], list(run_tests.ALL_BUCKETS))

    def test_none_and_zero_sha_trigger_full(self) -> None:
        plan_none = run_tests.plan_from_files(None)
        self.assertTrue(plan_none["full"])
        self.assertEqual(plan_none["buckets"], list(run_tests.ALL_BUCKETS))
        self.assertIsNone(run_tests.changed_files_range("0" * 40, "HEAD"))
        self.assertIsNone(run_tests.changed_files_range("", "HEAD"))

    def test_empty_list(self) -> None:
        plan = run_tests.plan_from_files([])
        self.assertFalse(plan["run_matrix"])
        self.assertFalse(plan["run_docs"])
        self.assertFalse(plan["needs_node"])
        self.assertFalse(plan["full"])
        self.assertEqual(plan["buckets"], [])

    def test_cli_plan_github_output_full(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gh_out = Path(tmp) / "github_output.txt"
            res = subprocess.run(
                [sys.executable, "-I", str(REPO / "scripts" / "run_tests.py"), "--plan", "--full", "--github-output", str(gh_out)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertTrue(payload["full"])
            self.assertEqual(payload["buckets"], list(run_tests.ALL_BUCKETS))
            kv = dict(line.split("=", 1) for line in gh_out.read_text(encoding="utf-8").splitlines() if "=" in line)
            self.assertEqual(kv["run_matrix"], "true")
            self.assertEqual(kv["run_docs"], "true")
            self.assertEqual(kv["needs_node"], "true")
            self.assertEqual(kv["full"], "true")
            self.assertEqual(kv["buckets"], ",".join(run_tests.ALL_BUCKETS))


if __name__ == "__main__":
    unittest.main(verbosity=2)
