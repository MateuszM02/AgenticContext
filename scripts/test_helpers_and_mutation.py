#!/usr/bin/env python3
"""Unit tests for agentic.test_helpers and scripts/mutation_check.py."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
for _p in (str(REPO), str(REPO / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from agentic.test_helpers import FakeWinPath, init_test_git, make_fake_cli  # noqa: E402
import mutation_check  # noqa: E402


class TestHelpersAndMutation(unittest.TestCase):
    def test_make_fake_cli_and_init_git(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cli = make_fake_cli(root / "bin", "demo", "import sys\nprint('ok', sys.argv[1:])\n")
            res = subprocess.run([str(cli), "hi"], capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("ok ['hi']", res.stdout)
            repo = init_test_git(root / "repo")
            cfg = subprocess.run(["git", "-C", str(repo), "config", "core.autocrlf"], capture_output=True, text=True, check=True)
            self.assertEqual(cfg.stdout.strip(), "false")

    def test_fake_win_path(self) -> None:
        p = FakeWinPath(r"D:\Tools\Git\cmd\git.exe", existing={r"D:\Tools\Git\bin\bash.exe"})
        cand = p.parent / ".." / "bin" / "bash.exe"
        self.assertTrue(cand.is_file())
        self.assertEqual(str(cand).replace("\\", "/").lower(), "d:/tools/git/bin/bash.exe")
        self.assertFalse((p.parent / "nope.exe").is_file())

    def test_mutation_check_killed_and_survived(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mod = root / "calc.py"
            mod.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            cmd_kill = f'{sys.executable} -c "import calc; assert calc.add(2, 3) == 5"'
            cmd_surv = f'{sys.executable} -c "import calc; assert calc.add(0, 0) == 0"'
            orig = mod.read_bytes()
            self.assertEqual(mutation_check.run_mutation(mod, 2, "a + b", "a - b", cmd_kill, cwd=root), "KILLED")
            self.assertEqual(mod.read_bytes(), orig)
            self.assertEqual(mutation_check.run_mutation(mod, 2, "a + b", "a - b", cmd_surv, cwd=root), "SURVIVED")
            self.assertEqual(mod.read_bytes(), orig)

            with self.assertRaises(ValueError):
                mutation_check.run_mutation(mod, 99, "a + b", "a - b", cmd_kill, cwd=root)
            with self.assertRaises(ValueError):
                mutation_check.run_mutation(mod, 0, "a + b", "a - b", cmd_kill, cwd=root)
            with self.assertRaises(ValueError):
                mutation_check.run_mutation(mod, 2, "nonexistent", "a - b", cmd_kill, cwd=root)
            self.assertEqual(mod.read_bytes(), orig)


if __name__ == "__main__":
    unittest.main(verbosity=2)
