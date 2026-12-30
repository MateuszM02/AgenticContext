#!/usr/bin/env python3
"""Unit tests for scripts/safe_hook_edit.py."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))

import safe_hook_edit  # noqa: E402


class TestSafeHookEdit(unittest.TestCase):
    def test_valid_swap_and_broken_candidate_preserves_original(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            hook = Path(td) / "demo_hook.py"
            hook.write_bytes(b"VAL = 1\n")
            ok_bad, msg_bad = safe_hook_edit.safe_replace_hook(hook, b"def broken(:\n")
            self.assertFalse(ok_bad)
            self.assertIn("syntax error", msg_bad)
            self.assertEqual(hook.read_bytes(), b"VAL = 1\n")

            ok_utf8, msg_utf8 = safe_hook_edit.safe_replace_hook(hook, b"\xff\xfe")
            self.assertFalse(ok_utf8)
            self.assertIn("invalid UTF-8", msg_utf8)
            self.assertEqual(hook.read_bytes(), b"VAL = 1\n")

            ok_imp, msg_imp = safe_hook_edit.safe_replace_hook(hook, b"import nonexistent_pkg_xyz_123\n")
            self.assertFalse(ok_imp)
            self.assertIn("import failed", msg_imp)
            self.assertEqual(hook.read_bytes(), b"VAL = 1\n")

            ok_good, _ = safe_hook_edit.safe_replace_hook(hook, b"VAL = 2\n")
            self.assertTrue(ok_good)
            self.assertEqual(hook.read_bytes(), b"VAL = 2\n")
            self.assertFalse((Path(td) / "__pycache__").exists())

    def test_refuses_protected_path_without_env(self) -> None:
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGENTIC_ALLOW_SELF_EDIT", None)
            ok, msg = safe_hook_edit.safe_replace_hook(REPO / "hooks" / "pretool.py", b"X = 1\n")
            self.assertFalse(ok)
            self.assertIn("protected path", msg)

    def test_cli_from_and_stdin_roundtrip(self) -> None:
        cli = [sys.executable, "-I", str(REPO / "scripts" / "safe_hook_edit.py")]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            hook = root / "cli_hook.py"
            cand = root / "cand.py"
            hook.write_bytes(b"V = 0\n")
            cand.write_bytes(b"V = 1\n")

            ok_from = subprocess.run([*cli, str(hook), "--from", str(cand)], capture_output=True, text=True, check=False)
            self.assertEqual(ok_from.returncode, 0, ok_from.stderr)
            self.assertEqual(hook.read_bytes(), b"V = 1\n")

            bad_from = root / "bad.py"
            bad_from.write_bytes(b"def oops(:\n")
            res_bad_from = subprocess.run([*cli, str(hook), "--from", str(bad_from)], capture_output=True, text=True, check=False)
            self.assertNotEqual(res_bad_from.returncode, 0)
            self.assertEqual(hook.read_bytes(), b"V = 1\n")

            ok_stdin = subprocess.run([*cli, str(hook), "--stdin"], input=b"V = 2\n", capture_output=True, check=False)
            self.assertEqual(ok_stdin.returncode, 0, ok_stdin.stderr.decode("utf-8", errors="replace"))
            self.assertEqual(hook.read_bytes(), b"V = 2\n")

            bad_stdin = subprocess.run([*cli, str(hook), "--stdin"], input=b"import nonexistent_pkg_xyz_999\n", capture_output=True, check=False)
            self.assertNotEqual(bad_stdin.returncode, 0)
            self.assertEqual(hook.read_bytes(), b"V = 2\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
