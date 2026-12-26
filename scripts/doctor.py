#!/usr/bin/env python3
"""Read-only diagnostic check for AgenticContext rules, JSON/plugin configs, hooks, memory store, and deps."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:
    tomllib = None  # type: ignore[assignment]

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import strip_jsonc, write_lf  # noqa: E402
from agentic.memory import load_entries, resolve_default_memory_dir, sync_store  # noqa: E402
from agentic.plugin import validate_plugin  # noqa: E402
from agentic.yaml_frontmatter import split_frontmatter  # noqa: E402

SCRIPTS_DIR = str(REPO / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
import sync_chat_prefs  # noqa: E402


def check_rule_budgets() -> dict:
    errors: list[str] = []
    g_path = REPO / ".rulesync" / "rules" / "global.md"
    if not g_path.is_file():
        errors.append("missing global.md")
    else:
        g_len = len(g_path.read_text(encoding="utf-8"))
        if g_len >= 6000:
            errors.append(f"global.md too long ({g_len} >= 6000 chars)")

    m_path = REPO / ".rulesync" / "rules" / "machine.md"
    if not m_path.is_file():
        errors.append("missing machine.md")
    else:
        m_lines = len(m_path.read_text(encoding="utf-8").splitlines())
        if m_lines > 15:
            errors.append(f"machine.md has {m_lines} lines (>15)")

    skills_dir = REPO / ".rulesync" / "skills"
    if skills_dir.is_dir():
        for sd in sorted(skills_dir.iterdir()):
            sm = sd / "SKILL.md"
            if sd.is_dir() and sm.is_file():
                fm, _ = split_frontmatter(sm.read_text(encoding="utf-8"))
                desc = str(fm.get("description") or "")
                if not desc:
                    errors.append(f"{sd.name}: missing description")
                elif len(desc) > 300:
                    errors.append(f"{sd.name}: description {len(desc)} > 300 chars")

    return {
        "name": "rule_budgets",
        "status": "fail" if errors else "ok",
        "detail": "; ".join(errors) if errors else "global.md < 6000 chars, machine.md <= 15 lines, skills <= 300 chars",
    }


def check_json_configs(home: Path) -> dict:
    errors: list[str] = []
    checked = 0
    for rel in (
        Path(".claude") / "settings.json",
        Path(".claude.json"),
        Path(".gemini") / "config" / "mcp_config.json",
        Path(".gemini") / "config" / "hooks.json",
        Path(".gemini") / "antigravity-cli" / "settings.json",
        Path(".codex") / "hooks.json",
        Path(".copilot") / "mcp-config.json",
        Path(".copilot") / "hooks" / "copilot-hooks.json",
        Path(".copilot") / "hooks" / "copilot-ide-hooks.json",
        Path(".cursor") / "mcp.json",
        Path(".cursor") / "hooks.json",
    ):
        p = home / rel
        try:
            if not p.is_file():
                continue
        except OSError as e:
            errors.append(f"{rel}: {e}")
            continue
        checked += 1
        try:
            data = json.loads(strip_jsonc(p.read_text(encoding="utf-8-sig")))
            if not isinstance(data, dict):
                errors.append(f"{rel}: top-level must be JSON object")
        except (OSError, ValueError) as e:
            errors.append(f"{rel}: {e}")

    plug_dir = home / ".gemini" / "config" / "plugins" / "agentic-context"
    try:
        has_plug = plug_dir.is_dir()
    except OSError:
        has_plug = False
    if has_plug:
        checked += 1
        errors.extend(f"plugin: {e}" for e in validate_plugin(plug_dir, run_agy_cli=False))

    if checked == 0:
        return {"name": "json_configs", "status": "warn", "detail": f"no config files found under {home}"}
    return {
        "name": "json_configs",
        "status": "fail" if errors else "ok",
        "detail": "; ".join(errors) if errors else f"{checked} JSON/plugin configs valid under {home}",
    }


def _validate_toml_text(text: str) -> str | None:
    if tomllib is not None:
        try:
            tomllib.loads(text)
            return None
        except Exception as e:
            return str(e)
    for idx, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("["):
            if not re.fullmatch(r"\[{1,2}[A-Za-z0-9_.\-\"':/ ]+\]{1,2}", s):
                return f"line {idx}: malformed table header {s!r}"
            continue
        if "=" not in s:
            return f"line {idx}: expected key = value"
        _, val = s.split("=", 1)
        val = val.strip()
        # Catch unescaped Windows backslashes inside TOML basic strings
        for m in re.finditer(r'"((?:\\.|[^"\\])*)"', val):
            inner = m.group(1)
            for bm in re.finditer(r"\\(.)", inner):
                if bm.group(1) not in ('"', "\\", "b", "t", "n", "f", "r", "u", "U"):
                    return f"line {idx}: invalid TOML escape \\{bm.group(1)}"
    return None


def check_codex_and_mcpls(home: Path, custom_home: bool = False) -> dict:
    errors: list[str] = []
    warns: list[str] = []
    checked = 0

    codex_toml = home / ".codex" / "config.toml"
    try:
        has_codex = codex_toml.is_file()
    except OSError as e:
        has_codex = False
        errors.append(f"codex config.toml: {e}")
    if has_codex:
        checked += 1
        try:
            err = _validate_toml_text(codex_toml.read_text(encoding="utf-8", errors="replace"))
            if err:
                errors.append(f"codex config.toml: {err}")
        except OSError as e:
            errors.append(f"codex config.toml: {e}")

    mcpls_toml = home / ".config" / "mcpls" / "mcpls.toml"
    try:
        has_mcpls = mcpls_toml.is_file()
    except OSError as e:
        has_mcpls = False
        errors.append(f"mcpls.toml: {e}")
    if has_mcpls:
        checked += 1
        try:
            txt = mcpls_toml.read_text(encoding="utf-8", errors="replace")
            err = _validate_toml_text(txt)
            if err:
                errors.append(f"mcpls.toml: {err}")
            elif not custom_home:
                for m in re.finditer(r'(?m)^\s*command\s*=\s*"((?:\\.|[^"\\])*)"', txt):
                    cmd_path = m.group(1).replace("\\\\", "\\")
                    if not Path(cmd_path).is_file() and not shutil.which(cmd_path):
                        warns.append(f"mcpls command missing: {cmd_path}")
        except OSError as e:
            errors.append(f"mcpls.toml: {e}")

    if checked == 0:
        return {"name": "codex_and_mcpls", "status": "ok", "detail": "no Codex/mcpls TOML configs present"}
    if errors:
        return {"name": "codex_and_mcpls", "status": "fail", "detail": "; ".join(errors)}
    if warns:
        return {"name": "codex_and_mcpls", "status": "warn", "detail": "; ".join(warns)}
    return {"name": "codex_and_mcpls", "status": "ok", "detail": f"{checked} TOML config(s) valid"}


def check_web_research_and_skills(home: Path, repo: Path = REPO, custom_home: bool = False) -> dict:
    errors: list[str] = []
    warns: list[str] = []

    vpy = home / ".local" / "share" / "agentic-context" / "web-research-venv" / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )
    try:
        has_vpy = vpy.is_file()
    except OSError:
        has_vpy = False
    if has_vpy:
        try:
            r = subprocess.run(
                [str(vpy), "-c", "import trafilatura; import ddgs"],
                capture_output=True, text=True, timeout=10,
            )
            if r.returncode != 0:
                errors.append("web-research venv missing trafilatura or ddgs")
        except (OSError, subprocess.SubprocessError) as e:
            errors.append(f"web-research venv check failed: {e}")

    skills_dir = repo / ".rulesync" / "skills"
    if not custom_home and skills_dir.is_dir():
        pycaches = [p for p in skills_dir.rglob("__pycache__") if p.is_dir()]
        if pycaches:
            warns.append(f"{len(pycaches)} __pycache__ dir(s) under .rulesync/skills (run --fix to clean)")

    if errors:
        return {"name": "web_research_and_skills", "status": "fail", "detail": "; ".join(errors)}
    if warns:
        return {"name": "web_research_and_skills", "status": "warn", "detail": "; ".join(warns)}
    return {"name": "web_research_and_skills", "status": "ok", "detail": "skills clean (0 __pycache__); web-research OK"}


def check_hooks_live() -> dict:
    errors: list[str] = []
    pretool = REPO / "hooks" / "pretool.py"
    dispatch = REPO / "hooks" / "dispatch.py"
    session_start = REPO / "hooks" / "session_start.py"
    try:
        r_cl = subprocess.run(
            [sys.executable, "-I", str(pretool)],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf ~"}, "cwd": str(REPO)}),
            capture_output=True, text=True, timeout=5,
        )
        if r_cl.returncode != 0 or json.loads(r_cl.stdout or "{}").get("hookSpecificOutput", {}).get("permissionDecision") != "deny":
            errors.append("Claude PreToolUse deny smoke failed")
    except Exception as e:
        errors.append(f"Claude PreToolUse error: {e}")

    try:
        r_ag = subprocess.run(
            [sys.executable, "-I", str(pretool)],
            input=json.dumps({"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": "rm -rf ~"}}, "cwd": str(REPO)}),
            capture_output=True, text=True, timeout=5,
        )
        if r_ag.returncode != 0 or json.loads(r_ag.stdout or "{}").get("decision") != "deny":
            errors.append("Antigravity PreToolUse deny smoke failed")
    except Exception as e:
        errors.append(f"Antigravity PreToolUse error: {e}")

    # Smoke-test unified dispatcher across all 5 agent formats
    dispatch_cases = (
        ("agy", {"toolCall": {"name": "run_command", "args": {"CommandLine": "rm -rf ~"}}, "cwd": str(REPO)},
         {"toolCall": {"name": "run_command", "args": {"CommandLine": "git status"}}, "cwd": str(REPO)},
         lambda d: d.get("decision")),
        ("claude", {"tool_name": "Bash", "tool_input": {"command": "rm -rf ~"}, "cwd": str(REPO)},
         {"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": str(REPO)},
         lambda d: d.get("hookSpecificOutput", {}).get("permissionDecision")),
        ("codex", {"tool_name": "shell", "tool_input": {"command": "rm -rf ~"}, "cwd": str(REPO)},
         {"tool_name": "shell", "tool_input": {"command": "git status"}, "cwd": str(REPO)},
         lambda d: d.get("hookSpecificOutput", {}).get("permissionDecision")),
        ("copilot", {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "rm -rf ~"}), "cwd": str(REPO)},
         {"toolName": "run_in_terminal", "toolArgs": json.dumps({"command": "git status"}), "cwd": str(REPO)},
         lambda d: d.get("permissionDecision")),
        ("cursor", {"command": "rm -rf ~", "cwd": str(REPO)},
         {"command": "git status", "cwd": str(REPO)},
         lambda d: d.get("permission")),
    )
    if dispatch.is_file():
        for tgt, deny_ev, allow_ev, getter in dispatch_cases:
            try:
                rd = subprocess.run([sys.executable, "-I", str(dispatch), "--target", tgt, "--event", "pre"],
                                    input=json.dumps(deny_ev), capture_output=True, text=True, timeout=5)
                ra = subprocess.run([sys.executable, "-I", str(dispatch), "--target", tgt, "--event", "pre"],
                                    input=json.dumps(allow_ev), capture_output=True, text=True, timeout=5)
                d_dec = getter(json.loads(rd.stdout or "{}")) if rd.stdout.strip() else None
                a_dec = getter(json.loads(ra.stdout or "{}")) if ra.stdout.strip() else "allow"
                if rd.returncode != 0 or d_dec != "deny":
                    errors.append(f"dispatch.py {tgt} deny smoke failed")
                if ra.returncode != 0 or a_dec not in ("allow", None):
                    errors.append(f"dispatch.py {tgt} allow smoke failed")
            except Exception as e:
                errors.append(f"dispatch.py {tgt} error: {e}")

    try:
        r_ss = subprocess.run(
            [sys.executable, "-I", str(session_start), "--format", "agy"],
            input=json.dumps({"workspacePath": str(REPO)}),
            capture_output=True, text=True, timeout=5,
        )
        if r_ss.returncode != 0 or not isinstance(json.loads(r_ss.stdout or "{}"), dict):
            errors.append("SessionStart hook failed")
    except Exception as e:
        errors.append(f"SessionStart error: {e}")

    return {
        "name": "hooks_live",
        "status": "fail" if errors else "ok",
        "detail": "; ".join(errors) if errors else "5-agent dispatch.py + pretool.py + SessionStart hooks OK",
    }


def check_memory_store(home: Path, custom_home: bool) -> dict:
    env = (
        {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
        if custom_home
        else None
    )
    store = resolve_default_memory_dir(home=home, env=env)
    if not store.is_dir():
        return {"name": "memory_store", "status": "ok", "detail": f"store not yet created ({store})"}
    items = load_entries(store)
    quarantine = (store / "archive" / "unparsed-conflicts").resolve()
    conflicts = [
        p for p in store.rglob("*.conflict*")
        if p.is_file() and quarantine not in p.resolve().parents
    ]
    if conflicts:
        return {
            "name": "memory_store",
            "status": "warn",
            "detail": f"{len(items)} active entries in {store}; {len(conflicts)} pending conflict files (run agent-memory sync)",
        }
    return {"name": "memory_store", "status": "ok", "detail": f"{len(items)} active entries in {store}"}


def check_chat_preferences() -> dict:
    try:
        ok = sync_chat_prefs.is_in_sync()
        detail = "chat/preferences.md matches global.md" if ok else "chat/preferences.md drifted (run scripts/sync_chat_prefs.py --write)"
    except Exception as e:
        ok = False
        detail = f"chat_preferences error: {e}"
    return {
        "name": "chat_preferences",
        "status": "ok" if ok else "warn",
        "detail": detail,
    }


def check_deps_lockfile() -> dict:
    lock_file = REPO / "package-lock.json"
    if not lock_file.is_file():
        return {"name": "deps_lockfile", "status": "fail", "detail": "missing package-lock.json"}
    try:
        lock = json.loads(lock_file.read_text(encoding="utf-8"))
    except ValueError as e:
        return {"name": "deps_lockfile", "status": "fail", "detail": f"invalid package-lock.json: {e}"}
    deprecated = [k or "<root>" for k, v in lock.get("packages", {}).items() if isinstance(v, dict) and v.get("deprecated")]
    if deprecated:
        return {"name": "deps_lockfile", "status": "fail", "detail": f"deprecated packages: {', '.join(deprecated[:5])}"}
    return {"name": "deps_lockfile", "status": "ok", "detail": "0 deprecated packages in package-lock.json"}


def check_env_and_tools() -> dict:
    core_missing = []
    if not shutil.which("git"):
        core_missing.append("git")
    if not shutil.which("node"):
        core_missing.append("node")
    if not (shutil.which("python3") or shutil.which("python")):
        core_missing.append("python")
    opt = (
        "gh", "rtk", "trivy", "opengrep", "claude", "agy",
        "ruff", "sqlite-utils", "sg", "mcp2cli", "actionlint", "hurl", "agent-browser",
    )
    present = [t for t in opt if shutil.which(t)]
    if core_missing:
        return {"name": "env_and_tools", "status": "warn", "detail": f"missing core tools: {', '.join(core_missing)}"}
    return {
        "name": "env_and_tools",
        "status": "ok",
        "detail": f"core ok (git, node, python); optional present: {', '.join(present) or 'none'}",
    }


def run_checks(home: Path, custom_home: bool) -> dict:
    checks = [
        check_rule_budgets(),
        check_json_configs(home),
        check_codex_and_mcpls(home, custom_home),
        check_web_research_and_skills(home, REPO, custom_home),
        check_hooks_live(),
        check_memory_store(home, custom_home),
        check_chat_preferences(),
        check_deps_lockfile(),
        check_env_and_tools(),
    ]
    if any(c["status"] == "fail" for c in checks):
        overall = "fail"
    elif any(c["status"] == "warn" for c in checks):
        overall = "warn"
    else:
        overall = "ok"
    return {"status": overall, "home": str(home), "checks": checks}


def auto_fix(home: Path, custom_home: bool, checks: list[dict]) -> list[str]:
    """Repairs safe local drift reported by doctor checks (chat prefs, pending memory conflicts, missing configs)."""
    fixed: list[str] = []
    by_name = {c["name"]: c for c in checks}

    if by_name.get("chat_preferences", {}).get("status") != "ok":
        expected = sync_chat_prefs.render_chat_preferences()
        write_lf(sync_chat_prefs.DEFAULT_OUT, expected)
        fixed.append("synced chat/preferences.md from .rulesync/rules/global.md")

    mem_chk = by_name.get("memory_store", {})
    if mem_chk.get("status") == "warn" and "pending conflict" in mem_chk.get("detail", ""):
        env = (
            {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
            if custom_home
            else None
        )
        store = resolve_default_memory_dir(home=home, env=env)
        res = sync_store(store)
        fixed.append(f"reconciled {res['reconciled']} memory conflict(s) in {store}")

    if by_name.get("web_research_and_skills", {}).get("status") == "warn":
        skills_dir = REPO / ".rulesync" / "skills"
        cleaned = 0
        if skills_dir.is_dir():
            for cache in list(skills_dir.rglob("__pycache__")):
                shutil.rmtree(cache, ignore_errors=True)
                cleaned += 1
        if cleaned:
            fixed.append(f"removed {cleaned} __pycache__ dir(s) under .rulesync/skills")

    if by_name.get("json_configs", {}).get("status") != "ok":
        try:
            from agentic.installer import rulesync_generate

            rulesync_generate(home)
            fixed.append(f"regenerated Claude/Antigravity configs under {home}")
        except SystemExit:
            pass
        except Exception:
            pass
    return fixed


DOCTOR_HELP = """\
Usage: agentic-doctor [options]
Check AgenticContext rules, Claude/Antigravity JSON & plugin configs, hooks, memory store, and deps.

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
