#!/usr/bin/env python3
"""Cross-OS runtime tests for install/uninstall shell & PowerShell wrappers and completions."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import find_bash  # noqa: E402


def _ps_shells() -> list[str]:
    shells: list[str] = []
    if os.name == "nt" and shutil.which("powershell.exe"):
        shells.append("powershell.exe")
    if shutil.which("pwsh"):
        shells.append("pwsh")
    return shells


class TestShellWrappers(unittest.TestCase):
    def test_install_and_uninstall_sh_flags_and_corrupt_manifest(self) -> None:
        bash = find_bash()
        if not bash:
            self.skipTest("no POSIX bash available")
        ins_help = subprocess.run([bash, str(REPO / "install.sh"), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(ins_help.returncode, 0, ins_help.stderr)
        self.assertIn("--defaults", ins_help.stdout)
        self.assertIn("--reconfigure-env", ins_help.stdout)
        for flag in ("--deps-approved", "--extensions", "--all-extensions", "--select-extensions"):
            self.assertIn(flag, ins_help.stdout)

        ins_missing = subprocess.run([bash, str(REPO / "install.sh"), "--home"], capture_output=True, text=True, check=False)
        self.assertEqual(ins_missing.returncode, 2)
        ins_ext_missing = subprocess.run([bash, str(REPO / "install.sh"), "--extensions"], capture_output=True, text=True, check=False)
        self.assertEqual(ins_ext_missing.returncode, 2)
        ins_bogus = subprocess.run([bash, str(REPO / "install.sh"), "--bogus-flag"], capture_output=True, text=True, check=False)
        self.assertEqual(ins_bogus.returncode, 2)
        self.assertIn("Unknown option", ins_bogus.stderr)
        if os.name != "nt":
            with tempfile.TemporaryDirectory() as empty_td:
                no_tty_env = {"HOME": empty_td, "PATH": f"{Path(bash).parent}:/usr/bin:/bin"}
                r_nt = subprocess.run(
                    [bash, str(REPO / "install.sh")],
                    env=no_tty_env,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                    timeout=15,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(r_nt.returncode, 1, r_nt.stderr + r_nt.stdout)
                self.assertIn("Non-interactive", r_nt.stderr + r_nt.stdout)

        uni_help = subprocess.run([bash, str(REPO / "uninstall.sh"), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(uni_help.returncode, 0, uni_help.stderr)

        uni_bad = subprocess.run([bash, str(REPO / "uninstall.sh"), "--bogus-flag"], capture_output=True, text=True, check=False)
        self.assertEqual(uni_bad.returncode, 2)

        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            manifest = home / ".local" / "state" / "agentic-context" / "install-manifest.json"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text("{corrupt json", encoding="utf-8")
            managed = home / ".claude" / "CLAUDE.md"
            managed.parent.mkdir(parents=True, exist_ok=True)
            managed.write_text("managed\n", encoding="utf-8")

            env = {**os.environ, "AGENTIC_CONTEXT_AUTO_UNINSTALL": "1"}
            res = subprocess.run(
                [bash, str(REPO / "uninstall.sh"), "--home", str(home)],
                cwd=str(REPO),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
            self.assertFalse(managed.exists())

    def test_bash_completions_runtime_and_no_stale_leak(self) -> None:
        bash = find_bash()
        if not bash:
            self.skipTest("no POSIX bash available")
        comp = (REPO / "completions" / "agentic-context.bash").as_posix()
        script = f"""
set -e
source "{comp}"
check_case() {{
  local expected="$1"; shift
  COMPREPLY=(stale_value)
  COMP_WORDS=("$@")
  COMP_CWORD=$(( ${{#COMP_WORDS[@]}} - 1 ))
  _agentic_context_complete
  local got="${{COMPREPLY[*]}}"
  if [[ "$got" == *stale_value* ]]; then
    echo "STALE LEAK for $*: $got" >&2
    exit 1
  fi
  if [ -n "$expected" ] && [[ " $got " != *" $expected "* ]]; then
    echo "MISSING '$expected' for $*: $got" >&2
    exit 1
  fi
}}
check_case "edit" agentic-context env ""
check_case "--browse" agentic-context env set "--"
check_case "--json" agentic-context lint-os "--"
check_case "--json" agentic-context impact "--"
check_case "--repo" agentic-context memory audit "--"
check_case "--defaults" agentic-context update "--"
check_case "--reconfigure-env" agentic-context install "--"
check_case "list" agentic-context skills sources ""
check_case "balanced" agentic-context repo setup-models ""
check_case "repos" agentic-context install --extensions ""
check_case "" agentic-context nonexistent "--"
COMP_WORDS=(agentic-context "")
COMP_CWORD=1
_agentic_context_complete
if [ "${{#COMPREPLY[@]}}" -le 10 ]; then
  echo "EXPECTED >10 ROOT COMPLETIONS, GOT ${{#COMPREPLY[@]}}: ${{COMPREPLY[*]}}" >&2
  exit 1
fi
COMP_WORDS=(agentic-context do)
COMP_CWORD=1
_agentic_context_complete
if [[ " ${{COMPREPLY[*]}} " != *" doctor "* ]]; then
  echo "MISSING doctor for 'agentic-context do': ${{COMPREPLY[*]}}" >&2
  exit 1
fi
for fn in _agentic_doctor_complete _ai_text_detect_complete _web_research_complete; do
  COMPREPLY=()
  COMP_WORDS=(tool)
  COMP_CWORD=0
  "$fn"
done
echo "OK_BASH_COMP"
"""
        res = subprocess.run([bash, "-c", script], capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr + "\n" + res.stdout)
        self.assertIn("OK_BASH_COMP", res.stdout)


class TestPowerShellWrappersAndCompletions(unittest.TestCase):
    def test_ps_help_unknown_flags_and_corrupt_manifest(self) -> None:
        shells = _ps_shells()
        if not shells:
            self.skipTest("no PowerShell executable available")
        for ps in shells:
            with self.subTest(shell=ps):
                r_ih = subprocess.run(
                    [ps, "-NoProfile", "-File", str(REPO / "install.ps1"), "-Help"],
                    capture_output=True, text=True, timeout=20, check=False,
                )
                self.assertEqual(r_ih.returncode, 0, r_ih.stderr)
                for tok in ("-Yes", "-ReconfigureEnv", "-Home"):
                    self.assertIn(tok, r_ih.stdout)

                r_uh = subprocess.run(
                    [ps, "-NoProfile", "-File", str(REPO / "uninstall.ps1"), "-Help"],
                    capture_output=True, text=True, timeout=20, check=False,
                )
                self.assertEqual(r_uh.returncode, 0, r_uh.stderr)
                for tok in ("-Yes", "-Home", "-Dir"):
                    self.assertIn(tok, r_uh.stdout)

                with tempfile.TemporaryDirectory() as td:
                    home = Path(td)
                    safe_env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
                    for script, bad in (
                        (REPO / "install.ps1", "-BogusFlag"),
                        (REPO / "install.ps1", "--bogus-flag"),
                        (REPO / "uninstall.ps1", "-BogusFlag"),
                        (REPO / "uninstall.ps1", "--bogus-flag"),
                    ):
                        r_bad = subprocess.run(
                            [ps, "-NoProfile", "-File", str(script), bad],
                            env=safe_env,
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                            timeout=20,
                            check=False,
                        )
                        self.assertNotEqual(r_bad.returncode, 0, f"{ps} {script.name} {bad} should fail")

                    manifest = home / ".local" / "state" / "agentic-context" / "install-manifest.json"
                    manifest.parent.mkdir(parents=True, exist_ok=True)
                    manifest.write_text("{bad json", encoding="utf-8")
                    managed = home / ".claude" / "CLAUDE.md"
                    managed.parent.mkdir(parents=True, exist_ok=True)
                    managed.write_text("managed\n", encoding="utf-8")
                    r_u = subprocess.run(
                        [ps, "-NoProfile", "-File", str(REPO / "uninstall.ps1"), "-Home", str(home), "-Yes"],
                        cwd=str(REPO),
                        env=safe_env,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                    self.assertEqual(r_u.returncode, 0, r_u.stdout + "\n" + r_u.stderr)
                    self.assertFalse(managed.exists())

    def test_ps_tab_expansion_matrix(self) -> None:
        shells = _ps_shells()
        if not shells:
            self.skipTest("no PowerShell executable available")
        completer = str(REPO / "completions" / "agentic-context-completer.ps1").replace("'", "''")
        cases_common = [
            ("agentic-context ", ["doctor", "env", "lint-os", "impact"]),
            ("agentic-context scan --a", ["--all"]),
            ("agentic-context env ", ["list", "edit", "set", "reset"]),
            ("agentic-context env set --b", ["--browse"]),
            ("agentic-context env set --d", ["--default"]),
            ("agentic-context lint-os --j", ["--json"]),
            ("agentic-context impact --j", ["--json"]),
            ("agentic-context memory audit --r", ["--repo"]),
            ("agentic-context memory audit --t", ["--threshold"]),
            ("agentic-context memory audit --j", ["--json"]),
            ("agentic-context memory audit --s", ["--store"]),
            ("agentic-context update --d", ["--defaults"]),
            ("agentic-context install --r", ["--reconfigure-env"]),
            ("agentic-context skills install --scope ", ["user", "project"]),
            ("agentic-context skills sources ", ["list", "add", "enable", "disable", "remove"]),
            ("agentic-context repo setup-models ", ["small", "balanced", "best"]),
            ("agentic-context install --extensions ", ["repos", "skills-hub"]),
            ("agentic-context harden-repo --d", ["--dry-run"]),
            ("agentic-context usage --r", ["--refresh"]),
            ("agentic-context tools ", ["list", "enable", "disable"]),
            ("web-research fetch --f", ["--format"]),
        ]
        # PowerShell 7+ also triggers native completers on bare single '-' and `& 'cmd'` calls
        cases_pwsh7_extra = [
            ("agentic-context scan -", ["--all"]),
            ("agentic-context lint-os -", ["--json"]),
            ("agentic-context memory audit -", ["--repo", "--threshold", "--json", "--store"]),
            ("& 'agentic-context.cmd' scan --", ["--all", "--help"]),
        ]
        for ps in shells:
            cases = cases_common + (cases_pwsh7_extra if Path(ps).stem.lower() == "pwsh" else [])
            cases_json = json.dumps(cases).replace("'", "''")
            ps_script = f"""
$ErrorActionPreference = 'Stop'
. '{completer}'
$cases = ConvertFrom-Json '{cases_json}'
foreach ($c in $cases) {{
  $inp = [string]$c[0]
  $want = @($c[1])
  $got = @((TabExpansion2 -inputScript $inp -cursorColumn $inp.Length).CompletionMatches | ForEach-Object {{ $_.CompletionText }})
  foreach ($w in $want) {{
    if ($got -notcontains $w) {{
      throw "Missing '$w' for '$inp' (got: $($got -join ','))"
    }}
  }}
}}
Write-Host 'OK_PS_COMP'
"""
            with self.subTest(shell=ps):
                res = subprocess.run([ps, "-NoProfile", "-Command", ps_script], capture_output=True, text=True, timeout=20, check=False)
                self.assertEqual(res.returncode, 0, res.stderr + "\n" + res.stdout)
                self.assertIn("OK_PS_COMP", res.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
