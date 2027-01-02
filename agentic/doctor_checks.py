"""Diagnostic checks and safe auto-repair helpers backing scripts/doctor.py."""
from __future__ import annotations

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

from agentic import REPO
from agentic.common import strip_jsonc, write_lf
from agentic.memory import load_entries, resolve_default_memory_dir, sync_store
from agentic.plugin import validate_plugin
from agentic.yaml_frontmatter import split_frontmatter


def _load_sync_chat_prefs():
    scripts_dir = str(REPO / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import sync_chat_prefs  # type: ignore

    return sync_chat_prefs


def check_rule_budgets() -> dict:
    errors: list[str] = []
    g_path = REPO / ".rulesync" / "rules" / "global.md"
    if not g_path.is_file():
        errors.append("missing global.md")
    elif len(g_path.read_text(encoding="utf-8")) >= 6000:
        errors.append(f"global.md too long ({len(g_path.read_text(encoding='utf-8'))} >= 6000 chars)")

    m_path = REPO / ".rulesync" / "rules" / "machine.md"
    if not m_path.is_file():
        errors.append("missing machine.md")
    elif len(m_path.read_text(encoding="utf-8").splitlines()) > 15:
        errors.append(f"machine.md has {len(m_path.read_text(encoding='utf-8').splitlines())} lines (>15)")

    for skills_dir in (REPO / ".rulesync" / "skills", *sorted((REPO / "extensions").glob("*/skills"))):
        if skills_dir.is_dir():
            for sd in sorted(skills_dir.iterdir()):
                sm = sd / "SKILL.md"
                if not (sd.is_dir() and sm.is_file()):
                    continue
                fm, _ = split_frontmatter(sm.read_text(encoding="utf-8"))
                desc = str(fm.get("description") or "")
                if not desc:
                    errors.append(f"{sd.name}: missing description")
                elif len(desc) > 300:
                    errors.append(f"{sd.name}: description {len(desc)} > 300 chars")

    for agents_dir in (REPO / ".rulesync" / "subagents", *sorted((REPO / "extensions").glob("*/subagents"))):
        if agents_dir.is_dir():
            for af in sorted(agents_dir.glob("*.md")):
                fm, _ = split_frontmatter(af.read_text(encoding="utf-8"))
                name = str(fm.get("name") or "")
                desc = str(fm.get("description") or "")
                if not name:
                    errors.append(f"subagent {af.name}: missing name")
                if not desc:
                    errors.append(f"subagent {af.name}: missing description")
                elif len(desc) > 300:
                    errors.append(f"subagent {af.name}: description {len(desc)} > 300 chars")

    return {
        "name": "rule_budgets",
        "status": "fail" if errors else "ok",
        "detail": "; ".join(errors) if errors else "global.md < 6000 chars, machine.md <= 15 lines, skills/subagents <= 300 chars",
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
        for m in re.finditer(r'"((?:\\.|[^"\\])*)"', val.strip()):
            for bm in re.finditer(r"\\(.)", m.group(1)):
                if bm.group(1) not in ('"', "\\", "b", "t", "n", "f", "r", "u", "U"):
                    return f"line {idx}: invalid TOML escape \\{bm.group(1)}"
    return None


def _check_toml_file(path: Path, label: str, errors: list[str], warns: list[str], check_commands: bool = False) -> int:
    try:
        exists = path.is_file()
    except OSError as e:
        errors.append(f"{label}: {e}")
        return 0
    if not exists:
        return 0
    try:
        txt = path.read_text(encoding="utf-8", errors="replace")
        err = _validate_toml_text(txt)
        if err:
            errors.append(f"{label}: {err}")
        elif check_commands:
            for m in re.finditer(r'(?m)^\s*command\s*=\s*"((?:\\.|[^"\\])*)"', txt):
                cmd_path = m.group(1).replace("\\\\", "\\")
                if not Path(cmd_path).is_file() and not shutil.which(cmd_path):
                    warns.append(f"mcpls command missing: {cmd_path}")
    except OSError as e:
        errors.append(f"{label}: {e}")
    return 1


def check_codex_and_mcpls(home: Path, custom_home: bool = False) -> dict:
    errors: list[str] = []
    warns: list[str] = []
    checked = _check_toml_file(home / ".codex" / "config.toml", "codex config.toml", errors, warns)
    checked += _check_toml_file(home / ".config" / "mcpls" / "mcpls.toml", "mcpls.toml", errors, warns, check_commands=not custom_home)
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
            r = subprocess.run([str(vpy), "-c", "import trafilatura; import ddgs"], capture_output=True, text=True, timeout=10)
            if r.returncode != 0:
                errors.append("web-research venv missing trafilatura or ddgs")
        except (OSError, subprocess.SubprocessError) as e:
            errors.append(f"web-research venv check failed: {e}")

    if not custom_home:
        skill_roots = [repo / ".rulesync" / "skills"]
        ext_root = repo / "extensions"
        if ext_root.is_dir():
            skill_roots.extend(p / "skills" for p in sorted(ext_root.iterdir()) if (p / "skills").is_dir())
        pycaches = [c for sr in skill_roots if sr.is_dir() for c in sr.rglob("__pycache__") if c.is_dir()]
        if pycaches:
            warns.append(f"{len(pycaches)} __pycache__ dir(s) under skills (run --fix to clean)")
    if errors:
        return {"name": "web_research_and_skills", "status": "fail", "detail": "; ".join(errors)}
    if warns:
        return {"name": "web_research_and_skills", "status": "warn", "detail": "; ".join(warns)}
    return {"name": "web_research_and_skills", "status": "ok", "detail": "skills clean (0 __pycache__); web-research OK"}


def _smoke_pretool_case(script: Path, payload: dict, getter, label: str, errors: list[str]) -> None:
    try:
        res = subprocess.run([sys.executable, "-I", str(script)], input=json.dumps(payload), capture_output=True, text=True, timeout=5)
        if res.returncode != 0 or getter(json.loads(res.stdout or "{}")) != "deny":
            errors.append(f"{label} deny smoke failed")
    except Exception as e:
        errors.append(f"{label} error: {e}")


def _smoke_dispatch_target(dispatch: Path, tgt: str, deny_ev: dict, allow_ev: dict, getter, errors: list[str]) -> None:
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


def check_hooks_live() -> dict:
    errors: list[str] = []
    pretool = REPO / "hooks" / "pretool.py"
    dispatch = REPO / "hooks" / "dispatch.py"
    session_start = REPO / "hooks" / "session_start.py"

    _smoke_pretool_case(
        pretool,
        {"tool_name": "Bash", "tool_input": {"command": "rm -rf ~"}, "cwd": str(REPO)},
        lambda d: d.get("hookSpecificOutput", {}).get("permissionDecision"),
        "Claude PreToolUse", errors,
    )
    _smoke_pretool_case(
        pretool,
        {"hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": {"CommandLine": "rm -rf ~"}}, "cwd": str(REPO)},
        lambda d: d.get("decision"),
        "Antigravity PreToolUse", errors,
    )
    if dispatch.is_file():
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
        for tgt, deny_ev, allow_ev, getter in dispatch_cases:
            _smoke_dispatch_target(dispatch, tgt, deny_ev, allow_ev, getter, errors)
    try:
        r_ss = subprocess.run([sys.executable, "-I", str(session_start), "--format", "agy"],
                              input=json.dumps({"workspacePath": str(REPO)}), capture_output=True, text=True, timeout=5)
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
    conflicts = [p for p in store.rglob("*.conflict*") if p.is_file() and quarantine not in p.resolve().parents]
    if conflicts:
        return {
            "name": "memory_store",
            "status": "warn",
            "detail": f"{len(items)} active entries in {store}; {len(conflicts)} pending conflict files (run agent-memory sync)",
        }
    return {"name": "memory_store", "status": "ok", "detail": f"{len(items)} active entries in {store}"}


def check_chat_preferences() -> dict:
    try:
        sync_chat_prefs = _load_sync_chat_prefs()
        ok = sync_chat_prefs.is_in_sync()
        detail = "chat/preferences.md matches global.md" if ok else "chat/preferences.md drifted (run scripts/sync_chat_prefs.py --write)"
    except Exception as e:
        ok = False
        detail = f"chat_preferences error: {e}"
    return {"name": "chat_preferences", "status": "ok" if ok else "warn", "detail": detail}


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
    core_missing = [t for t in ("git", "node") if not shutil.which(t)]
    if not (shutil.which("python3") or shutil.which("python")):
        core_missing.append("python")
    opt = (
        "gh", "rtk", "trivy", "opengrep", "mcpls", "codebase-memory-mcp", "fast-anything",
        "skillspector", "web-research", "claude", "agy",
        "ruff", "sqlite-utils", "sg", "mcp2cli", "actionlint", "hurl", "agent-browser", "rg", "jq",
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
    overall = "fail" if any(c["status"] == "fail" for c in checks) else "warn" if any(c["status"] == "warn" for c in checks) else "ok"
    return {"status": overall, "home": str(home), "checks": checks}


def auto_fix(home: Path, custom_home: bool, checks: list[dict]) -> list[str]:
    """Repairs safe local drift reported by doctor checks (chat prefs, pending memory conflicts, missing configs)."""
    fixed: list[str] = []
    by_name = {c["name"]: c for c in checks}
    if by_name.get("chat_preferences", {}).get("status") != "ok":
        sync_chat_prefs = _load_sync_chat_prefs()
        write_lf(sync_chat_prefs.DEFAULT_OUT, sync_chat_prefs.render_chat_preferences())
        fixed.append("synced chat/preferences.md from .rulesync/rules/global.md")
    mem_chk = by_name.get("memory_store", {})
    if mem_chk.get("status") == "warn" and "pending conflict" in mem_chk.get("detail", ""):
        env = {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")} if custom_home else None
        store = resolve_default_memory_dir(home=home, env=env)
        res = sync_store(store)
        fixed.append(f"reconciled {res['reconciled']} memory conflict(s) in {store}")
    if by_name.get("web_research_and_skills", {}).get("status") == "warn":
        skill_roots = [REPO / ".rulesync" / "skills"]
        ext_root = REPO / "extensions"
        if ext_root.is_dir():
            skill_roots.extend(p / "skills" for p in sorted(ext_root.iterdir()) if (p / "skills").is_dir())
        cleaned = 0
        for skills_dir in skill_roots:
            if skills_dir.is_dir():
                for cache in list(skills_dir.rglob("__pycache__")):
                    shutil.rmtree(cache, ignore_errors=True)
                    cleaned += 1
        if cleaned:
            fixed.append(f"removed {cleaned} __pycache__ dir(s) under skills")
    if by_name.get("json_configs", {}).get("status") != "ok":
        try:
            from agentic.installer import rulesync_generate

            rulesync_generate(home)
            fixed.append(f"regenerated Claude/Antigravity configs under {home}")
        except (SystemExit, Exception):
            pass
    return fixed
