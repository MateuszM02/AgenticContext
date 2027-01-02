#!/usr/bin/env python3
"""Unit tests for agentic.cross_os_lint and `agentic-context lint-os`."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.cross_os_lint import lint_paths, lint_python_source, lint_repo_gitattributes  # noqa: E402
from agentic.shell_lint import lint_shell_paths  # noqa: E402


class TestCrossOsLint(unittest.TestCase):
    def test_rules_cos001_to_cos004(self) -> None:
        src = (
            "import shlex, subprocess\n"
            "from pathlib import Path\n"
            "HOME_CFG = Path.home() / '.cfg'\n"
            "def f(raw, p, root):\n"
            "    a = shlex.split(raw)\n"
            "    subprocess.run(['bash', '-n', 'x.sh'])\n"
            "    subprocess.run(['zsh', '-n', 'x.zsh'])\n"
            "    return str(p.relative_to(root))\n"
        )
        rules = [item["rule"] for item in lint_python_source(src, "demo.py")]
        self.assertEqual(rules, ["COS003", "COS001", "COS002", "COS002", "COS004"])

    def test_suppression_and_clean_negative(self) -> None:
        src = (
            "import os, shlex, shutil, subprocess\n"
            "from pathlib import Path\n"
            "def _h():\n"
            "    try:\n"
            "        return Path.home()\n"
            "    except RuntimeError:\n"
            "        return None\n"
            "def f(raw, p, root):\n"
            "    a = shlex.split(raw, posix=False)\n"
            "    b = shlex.split(raw)  # cross-os-ok\n"
            "    if os.name != 'nt':\n"
            "        c = shlex.split(raw)\n"
            "    if os.name == 'nt':\n"
            "        d = shlex.split(raw, posix=False)\n"
            "    else:\n"
            "        d = shlex.split(raw)\n"
            "    if shutil.which('zsh'):\n"
            "        subprocess.run(['zsh', '-n', 'x.zsh'], check=False)\n"
            "    subprocess.run(['bash', '-c', 'echo'], check=False)  # noqa: cross-os\n"
            "    return p.relative_to(root).as_posix()\n"
        )
        self.assertEqual(lint_python_source(src, "clean.py"), [])
        # Guarding zsh must NOT suppress bare 'bash' COS002
        bad_zsh_guard = (
            "import shutil, subprocess\n"
            "if shutil.which('zsh'):\n"
            "    subprocess.run(['bash', '-n', 'x.sh'], check=False)\n"
        )
        self.assertEqual([i["rule"] for i in lint_python_source(bad_zsh_guard, "bad.py")], ["COS002"])

    def test_zsh_negation_or_and_cos006_cos007(self) -> None:
        neg_zsh = (
            "import shutil, subprocess\n"
            "if not shutil.which('zsh'):\n"
            "    subprocess.run(['zsh', '-n', 'x.zsh'], check=False)\n"
            "else:\n"
            "    subprocess.run(['zsh', '-n', 'ok.zsh'], check=False)\n"
        )
        hits = lint_python_source(neg_zsh, "neg.py")
        self.assertEqual([(h["line"], h["rule"]) for h in hits], [(3, "COS002")])

        or_zsh = (
            "import shutil, subprocess\n"
            "if True or shutil.which('zsh'):\n"
            "    subprocess.run(['zsh', '-n', 'x.zsh'], check=False)\n"
        )
        self.assertEqual([h["rule"] for h in lint_python_source(or_zsh, "or.py")], ["COS002"])

        and_zsh = (
            "import shutil, subprocess\n"
            "if True and shutil.which('zsh'):\n"
            "    subprocess.run(['zsh', '-n', 'ok.zsh'], check=False)\n"
        )
        self.assertEqual(lint_python_source(and_zsh, "and.py"), [])

        cos67 = (
            "import os\n"
            "from unittest import mock\n"
            "from unittest.mock import patch\n"
            "def f(p):\n"
            "    patch('mod.os.name', 'nt')\n"
            "    mock.patch.object(os, 'name', 'nt')\n"
            "    patch.object(mod.os, 'name', 'nt')  # cross-os-ok\n"
            "    p.chmod(0o000)\n"
            "    os.chmod(p, 0)\n"
            "    p.chmod(0o000)  # cross-os-ok\n"
            "    p.chmod(0o755)\n"
        )
        hits67 = lint_python_source(cos67, "test_bad.py")
        self.assertEqual(
            [(h["line"], h["rule"]) for h in hits67],
            [(5, "COS006"), (6, "COS006"), (8, "COS007"), (9, "COS007")],
        )

    def test_cos005_gitattributes_and_cli_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "install.sh").write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            bad = root / "app.py"
            bad.write_text("import shlex\nx = shlex.split('a b')\n", encoding="utf-8")
            self.assertEqual([i["rule"] for i in lint_repo_gitattributes(root)], ["COS005"])
            (root / ".gitattributes").write_text("*.txt text eol=lf\n# *.sh text eol=lf\n", encoding="utf-8")
            self.assertEqual([i["rule"] for i in lint_repo_gitattributes(root)], ["COS005"])
            (root / ".gitattributes").write_text("*.sh text eol=lf\n", encoding="utf-8")
            self.assertEqual(lint_repo_gitattributes(root), [])
            res = subprocess.run(
                [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "lint-os", str(root), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 1, res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual([i["rule"] for i in payload], ["COS001"])
            self.assertEqual(len(lint_paths([root / "clean_none.py"], root=root)), 0)

    def test_cos008_py39_syntax_gate(self) -> None:
        bad = "def f(x):\n    match x:\n        case 1:\n            return 1\n"
        hits = lint_python_source(bad, "py310.py")
        self.assertEqual([h["rule"] for h in hits], ["COS008"])
        suppressed = "def f(x):\n    match x:  # cross-os-ok\n        case 1:\n            return 1\n"
        self.assertEqual(lint_python_source(suppressed, "py310.py"), [])
        self.assertEqual(lint_python_source("def f(x):\n    return x\n", "ok.py"), [])

    def test_shell_lint_cos009_to_cos013(self) -> None:
        import shutil
        from unittest import mock

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bom_sh = root / "bom.sh"
            bom_sh.write_bytes(b"\xef\xbb\xbf#!/bin/sh\r\necho hi\r\n")
            good_sh = root / "good.sh"
            good_sh.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            bad_sh = root / "bad.sh"
            bad_sh.write_text("#!/bin/sh\nif true; then\n  echo hi\n", encoding="utf-8")
            bad_zsh = root / "_demo"
            bad_zsh.write_text("#compdef demo\nlocal cur=${words[CURRENT]}\n", encoding="utf-8")
            good_ps = root / "ok.ps1"
            good_ps.write_text("param([string]$Name = 'world')\nWrite-Host $Name\n", encoding="utf-8")
            bad_ps = root / "bad.ps1"
            bad_ps.write_text(
                "[CmdletBinding()]\nparam([string]$Root = $PSScriptRoot)\n"
                "$x = $a ?? 'b'\n"
                "Out-File -FilePath x.txt -Encoding UTF8\n"
                "if ($true {\n",
                encoding="utf-8",
            )
            bad_comp = root / "bad.bash"
            bad_comp.write_text(
                "_bad_comp() { :; }\ncomplete -F _bad_comp badcmd\n",
                encoding="utf-8",
            )

            hits_sh = lint_shell_paths([bom_sh, good_sh, bad_sh, bad_zsh], root=root, check_shells=True, check_completions=False)
            rules_by_file = {(h["file"], h["rule"]) for h in hits_sh}
            self.assertIn(("bom.sh", "COS009"), rules_by_file)
            self.assertIn(("bad.sh", "COS010"), rules_by_file)
            self.assertIn(("_demo", "COS012"), rules_by_file)
            self.assertFalse(any(f == "good.sh" for f, _ in rules_by_file))

            hits_ps = lint_shell_paths([good_ps, bad_ps], root=root, check_shells=True, check_completions=False)
            ps_msgs = [str(h["message"]) for h in hits_ps if h["file"] == "bad.ps1" and h["rule"] == "COS011"]
            self.assertTrue(any("$PSScriptRoot" in m for m in ps_msgs), ps_msgs)
            self.assertTrue(any("??/??=" in m for m in ps_msgs), ps_msgs)
            self.assertTrue(any("BOM" in m for m in ps_msgs), ps_msgs)
            if shutil.which("pwsh"):
                self.assertTrue(any("AST:" in m for m in ps_msgs), ps_msgs)
            self.assertEqual([h for h in hits_ps if h["file"] == "ok.ps1"], [])

            # Mock missing pwsh: static PS 5.1 checks still run cleanly without crashing
            with mock.patch("agentic.shell_lint._ps_shells", return_value=[]):
                mocked = lint_shell_paths([bad_ps], root=root, check_shells=True, check_completions=False)
                self.assertTrue(any("??/??=" in str(h["message"]) for h in mocked))

            hits_comp = lint_shell_paths([bad_comp], root=root, check_shells=False, check_completions=True)
            self.assertEqual([h["rule"] for h in hits_comp], ["COS013"])
            self.assertIn("stale", str(hits_comp[0]["message"]))

    def test_cli_lint_os_shells_and_completions_repo_clean(self) -> None:
        res = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "lint-os", "--shells", "--completions", "--json", str(REPO)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(json.loads(res.stdout), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
