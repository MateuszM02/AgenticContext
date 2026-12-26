#!/usr/bin/env python3
"""Read-only diagnostic check for AgenticContext rules, JSON/plugin configs, hooks, memory store, and deps."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.doctor_checks import (  # noqa: E402
    _validate_toml_text,
    auto_fix,
    check_chat_preferences,
    check_codex_and_mcpls,
    check_deps_lockfile,
    check_env_and_tools,
    check_hooks_live,
    check_json_configs,
    check_memory_store,
    check_rule_budgets,
    check_web_research_and_skills,
    run_checks,
)

__all__ = [
    "_validate_toml_text",
    "auto_fix",
    "check_chat_preferences",
    "check_codex_and_mcpls",
    "check_deps_lockfile",
    "check_env_and_tools",
    "check_hooks_live",
    "check_json_configs",
    "check_memory_store",
    "check_rule_budgets",
    "check_web_research_and_skills",
    "run_checks",
]

DOCTOR_HELP = """\
Usage: agentic-doctor [options]
Check AgenticContext rules, JSON/TOML & plugin configs across Claude Code, Antigravity, Codex, Copilot, and Cursor.

  --home DIR    check configs under DIR instead of real HOME
  --fix         auto-repair safe drift (chat preferences, memory conflicts, missing generated configs)
  --json        emit JSON report
  -h, --help    show this help message and exit

Examples:
  agentic-doctor
  agentic-doctor --fix
  agentic-doctor --json
"""


def main() -> int:
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(DOCTOR_HELP, end="")
        return 0
    ap = argparse.ArgumentParser(
        prog="agentic-doctor",
        usage="agentic-doctor [--home DIR] [--fix] [--json]",
        description="Read-only diagnostic check (with optional --fix auto-repair) for AgenticContext.",
        epilog="Examples:\n  agentic-doctor\n  agentic-doctor --fix\n  agentic-doctor --json",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--home", type=Path, help="check configs under this folder instead of real HOME")
    ap.add_argument("--fix", action="store_true", help="auto-repair safe drift (chat prefs, conflicts, configs)")
    ap.add_argument("--json", action="store_true", help="emit JSON report")
    args = ap.parse_args()

    home = (args.home or Path.home()).resolve()
    report = run_checks(home, bool(args.home))
    fixed: list[str] = []
    if args.fix and report["status"] != "ok":
        fixed = auto_fix(home, bool(args.home), report["checks"])
        if fixed:
            report = run_checks(home, bool(args.home))
    if fixed:
        report["fixed"] = fixed

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for item in fixed:
            print(f"[FIXED] {item}")
        for c in report["checks"]:
            print(f"[{c['status'].upper()}] {c['name']}: {c['detail']}")
        print(f"overall: {report['status']}")
    return 1 if report["status"] == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
