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


if __name__ == "__main__":
    unittest.main(verbosity=2)
