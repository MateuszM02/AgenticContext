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
        self.assertTrue(plan["needs_node"])
        self.assertEqual(plan["matrix_buckets"], ["hooks", "usage", "modular"])
        self.assertNotIn("ecosystem", plan["buckets"])
        pure_usage = run_tests.plan_from_files(["scripts/test_usage.py"])
        self.assertEqual(pure_usage["matrix_buckets"], ["usage"])
        self.assertFalse(pure_usage["needs_node"])

    def test_fixed_bucket_mappings(self) -> None:
        lic = run_tests.plan_from_files(["LICENSE.md"])
        self.assertIn("modular", lic["buckets"])
        self.assertIn("docs", lic["buckets"])
        upd = run_tests.plan_from_files(["scripts/update_deps.py"])
        self.assertIn("modular", upd["buckets"])
        self.assertIn("ecosystem", upd["buckets"])
        sl = run_tests.plan_from_files(["scripts/statusline.py"])
        self.assertEqual(sl["matrix_buckets"], ["usage", "modular", "ecosystem"])
        cc = run_tests.plan_from_files(["agentic/cli_commands.py"])
        self.assertIn("usage", cc["buckets"])
        self.assertIn("installers", cc["buckets"])
        self.assertEqual(run_tests.plan_from_files(["scripts/test_installers_and_completions.py"])["matrix_buckets"], ["installers"])
        self.assertEqual(run_tests.plan_from_files(["scripts/test_coverage_gaps.py"])["matrix_buckets"], ["modular"])
        sub = run_tests.plan_from_files(["extensions/writing-prose/subagents/ai-detector.md"])
        self.assertIn("ai_text", sub["buckets"])
        self.assertIn("ecosystem", sub["buckets"])
        self.assertIn("installers", run_tests.plan_from_files(["agentic/installer/deps.py"])["buckets"])
        self.assertIn("installers", run_tests.plan_from_files(["agentic/extensions/picker.py"])["buckets"])
        self.assertIn("ecosystem", run_tests.plan_from_files(["agentic/cli_browser.py"])["buckets"])
        self.assertIn("ecosystem", run_tests.plan_from_files(["agentic/cli_repo.py"])["buckets"])
        up = run_tests.plan_from_files(["agentic/usage_providers.py"])
        self.assertIn("hooks", up["buckets"])
        self.assertIn("usage", up["buckets"])
        self.assertIn("docs", run_tests.plan_from_files(["THIRD_PARTY_NOTICES.md"])["buckets"])
        self.assertIn("docs", run_tests.plan_from_files([".gitattributes"])["buckets"])
        cl = run_tests.plan_from_files(["claude/settings.json"])
        self.assertTrue({"hooks", "ecosystem", "installers"}.issubset(cl["buckets"]))
        self.assertIn("usage", run_tests.plan_from_files(["hooks/dispatch.py"])["buckets"])
        self.assertIn("usage", run_tests.plan_from_files(["hooks/memory_recall.py"])["buckets"])
        ac = run_tests.plan_from_files(["scripts/agentic_cli.py"])
        self.assertTrue({"modular", "ecosystem", "installers"}.issubset(ac["buckets"]))
        yf = run_tests.plan_from_files(["agentic/yaml_frontmatter.py"])
        self.assertTrue({"modular", "ai_text", "ecosystem"}.issubset(yf["buckets"]))

    def test_changed_files_range_real_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / "a.txt").write_text("1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "c1"], check=True)
            sha1 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            (repo / "b.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "b.py"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "c2"], check=True)
            sha2 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            orig_repo = run_tests.REPO
            run_tests.REPO = repo
            try:
                self.assertEqual(run_tests.changed_files_range(sha1, sha2), ["b.py"])
            finally:
                run_tests.REPO = orig_repo

    def test_ci_workflow_contract(self) -> None:
        txt = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("contents: read", txt)
        self.assertIn("ci-gate:", txt)
        self.assertIn("if: always()", txt)
        for os_name in ("ubuntu-latest", "windows-latest", "macos-latest"):
            self.assertIn(os_name, txt)
        self.assertIn("scripts/agentic_cli.py lint-os .", txt)
        self.assertIn("Install actionlint", txt)
        self.assertIn("sha256sum -c -", txt)
        self.assertIn("needs_node", txt)
        self.assertIn("tier: ${{ steps.plan.outputs.tier }}", txt)
        self.assertIn("--tier", txt)
        self.assertIsNone(run_tests.changed_files_range("0" * 40, "HEAD"))
        self.assertTrue(run_tests.plan_from_files(None)["full"])
        # Ensure run: blocks do not interpolate raw ${{ github.event.* }} expressions directly
        in_run = False
        run_indent = 0
        for line in txt.splitlines():
            stripped = line.lstrip()
            indent = len(line) - len(stripped)
            if stripped.startswith("run:"):
                in_run = stripped.endswith("|") or stripped.endswith(">")
                run_indent = indent
                if not in_run:
                    self.assertNotIn("github.event.", stripped)
                continue
            if in_run:
                if stripped and indent <= run_indent:
                    in_run = False
                else:
                    self.assertNotIn("github.event.", stripped)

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

    def test_detect_job_bash_script_modes(self) -> None:
        import os
        import shutil

        if os.name == "nt":
            self.skipTest("ci.yml detect job runs on ubuntu-latest")
        bash = shutil.which("bash")
        if not bash or not shutil.which("python3"):
            self.skipTest("no bash/python3 available")
        ci_txt = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        marker = "        run: |\n"
        plan_idx = ci_txt.index("- id: plan")
        script_start = ci_txt.index(marker, plan_idx) + len(marker)
        script_end = ci_txt.index("\n  test:", script_start)
        bash_script = "\n".join(ln[10:] for ln in ci_txt[script_start:script_end].splitlines())

        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "-C", str(repo), "init", "-q", "-b", "main"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            (repo / "scripts").mkdir()
            shutil.copy2(REPO / "scripts" / "run_tests.py", repo / "scripts" / "run_tests.py")
            (repo / "agentic").mkdir()
            shutil.copy2(REPO / "agentic" / "common.py", repo / "agentic" / "common.py")
            (repo / "agentic" / "__init__.py").write_text("", encoding="utf-8")
            (repo / "README.md").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "c1"], check=True)
            sha1 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
            (repo / "README.md").write_text("v2\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "c2"], check=True)
            sha2 = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

            def run_detect(extra_env: dict[str, str]) -> dict[str, str]:
                gh_out = repo / f"out-{len(os.listdir(repo))}.txt"
                env = {**os.environ, "GITHUB_OUTPUT": str(gh_out), "GITHUB_REF": "refs/heads/main", **extra_env}
                res = subprocess.run([bash, "-euo", "pipefail", "-c", bash_script], cwd=str(repo), env=env, capture_output=True, text=True, check=False)
                self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
                return dict(ln.split("=", 1) for ln in gh_out.read_text(encoding="utf-8").splitlines() if "=" in ln)

            pr = run_detect({"EVENT_NAME": "pull_request", "PR_BASE": sha1, "PR_HEAD": sha2, "PUSH_BEFORE": "", "PUSH_SHA": "", "INPUT_FULL": "false"})
            self.assertEqual((pr["run_matrix"], pr["run_docs"], pr["full"], pr["tier"]), ("false", "true", "false", "system"))
            zs = run_detect({"EVENT_NAME": "push", "PR_BASE": "", "PR_HEAD": "", "PUSH_BEFORE": "0" * 40, "PUSH_SHA": sha2, "INPUT_FULL": "false"})
            self.assertEqual((zs["run_matrix"], zs["run_docs"], zs["full"], zs["tier"]), ("true", "true", "true", "system"))
            wf = run_detect({"EVENT_NAME": "workflow_dispatch", "PR_BASE": "", "PR_HEAD": "", "PUSH_BEFORE": "", "PUSH_SHA": "", "INPUT_FULL": "true"})
            self.assertEqual((wf["full"], wf["tier"]), ("true", "all"))
            dm = run_detect({"EVENT_NAME": "workflow_dispatch", "PR_BASE": "", "PR_HEAD": "", "PUSH_BEFORE": "", "PUSH_SHA": "", "INPUT_FULL": "false"})
            self.assertEqual((dm["run_matrix"], dm["run_docs"], dm["tier"]), ("false", "true", "system"))

    def test_all_test_files_mapped_and_node_buckets(self) -> None:
        self.assertTrue({"modular", "ecosystem", "installers"}.issubset(run_tests.NODE_BUCKETS))
        test_files = [
            *sorted((REPO / "scripts").glob("test_*.py")),
            *sorted((REPO / "scripts").glob("_test_*.py")),
            *sorted((REPO / "scripts").glob("verify_*.py")),
            *sorted((REPO / "hooks").glob("test_*.py")),
            *sorted((REPO / "hooks").glob("_test_*.py")),
        ]
        self.assertGreater(len(test_files), 10)
        unmapped: list[str] = []
        for tf in test_files:
            rel = tf.relative_to(REPO).as_posix()
            plan = run_tests.plan_from_files([rel])
            if plan["full"] or not plan["buckets"]:
                unmapped.append(rel)
        self.assertEqual(unmapped, [], f"test file(s) missing from BUCKET_RULES: {unmapped}")

    def test_all_bucket_test_files_are_executed_by_run_bucket(self) -> None:
        src = (REPO / "scripts" / "run_tests.py").read_text(encoding="utf-8")
        test_files = [
            *sorted((REPO / "scripts").glob("test_*.py")),
            *sorted((REPO / "hooks").glob("test_*.py")),
        ]
        # Verify each test script appears inside run_bucket / _run_ecosystem / _run_installers body.
        exec_section = src.split("def _run_ecosystem(", 1)[1].split("def _write_github_output(", 1)[0]
        missing = [
            tf.relative_to(REPO).as_posix()
            for tf in test_files
            if tf.relative_to(REPO).as_posix() not in exec_section
        ]
        self.assertEqual(missing, [], f"test file(s) not executed by run_bucket: {missing}")

    def test_two_tier_filtering(self) -> None:
        from unittest import mock

        for rel in (
            ".rulesync/skills/repo-architect/scripts/audit_layout.py",
            ".rulesync/skills/upgrade-loop/scripts/repo_metrics.py",
            ".rulesync/skills/readme-craft/scripts/audit_readme.py",
            "extensions/cross-os-ci/skills/cross-os-cli-kit/scripts/check_cli_parity.py",
        ):
            self.assertIn("modular", run_tests.plan_from_files([rel])["buckets"], rel)

        recorded: list[str] = []
        with mock.patch.object(run_tests, "_run", side_effect=lambda cmd, _lbl, **_kw: recorded.append(cmd[-1]) or True):
            run_tests.run_bucket("modular", tier="system")
        self.assertIn("scripts/test_modular.py", recorded)
        self.assertFalse(set(recorded) & run_tests.UNIT_ONLY_SCRIPTS)

        recorded.clear()
        with mock.patch.object(run_tests, "_run", side_effect=lambda cmd, _lbl, **_kw: recorded.append(cmd[-1]) or True):
            run_tests.run_bucket("modular", tier="all")
        self.assertIn("scripts/test_wave7_edges.py", recorded)
        self.assertIn("scripts/test_maintainer_and_auditors.py", recorded)

        inst_rec: list[str] = []
        with mock.patch.object(run_tests, "_run", side_effect=lambda cmd, lbl, **_kw: inst_rec.append(lbl) or True):
            run_tests.run_bucket("installers", tier="system")
        self.assertIn("installers:doctor-smoke", inst_rec)
        self.assertIn("installers:ext-install-smoke", inst_rec)
        self.assertIn("installers:ext-remove-smoke", inst_rec)
        self.assertNotIn("installers:lifecycle", inst_rec)
        self.assertNotIn("installers:deps-and-parity", inst_rec)

        inst_rec.clear()
        with mock.patch.object(run_tests, "_run", side_effect=lambda cmd, lbl, **_kw: inst_rec.append(lbl) or True):
            run_tests.run_bucket("installers", tier="all")
        self.assertIn("installers:lifecycle", inst_rec)
        self.assertIn("installers:deps-and-parity", inst_rec)


if __name__ == "__main__":
    unittest.main(verbosity=2)
