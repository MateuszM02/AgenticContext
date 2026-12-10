"""Rulesync generation, permission preservation, plugin staging, Claude settings, and git hooks."""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import (
    MANAGED_HOOK_MARKERS,
    STATUSLINE_MARKERS,
    deep_merge,
    mcp_servers_of,
    read_json,
    run_cmd,
    upsert_managed_block,
    write_lf,
)
from agentic.installer.deps import bin_path
from agentic.memory.paths import resolve_default_memory_dir
from agentic.plugin import build_plugin, validate_plugin
from agentic.rules_gen import hook_command, render_machine_rules


def managed_permission_denies(target: str, home: Path | None = None) -> set[str]:
    """Returns deny strings generated from .rulesync/permissions.jsonc for `claudecode` or `antigravity-cli`."""
    perm_file = REPO / ".rulesync" / "permissions.jsonc"
    if not perm_file.is_file():
        return set()
    cfg = read_json(perm_file).get("permission") or {}
    tool_map = (
        {"read": "Read", "edit": "Edit", "write": "Write", "bash": "Bash"}
        if target == "claudecode"
        else {"read": "read_file", "edit": "write_file", "write": "write_file", "bash": "command"}
    )
    homes = {h.as_posix().rstrip("/") for h in ((home, home.resolve()) if home else (Path.home(), Path.home().resolve()))}
    denies: set[str] = set()
    for cat, rules in cfg.items():
        if not isinstance(rules, dict):
            continue
        tname = tool_map.get(cat, cat)
        for pat, action in rules.items():
            if action != "deny":
                continue
            denies.add(f"{tname}({pat})")
            if target != "claudecode":
                if cat == "read":
                    if pat.startswith("~/"):
                        rel = pat[2:]
                        if rel.endswith("/**"):
                            rel = rel[:-3]
                        elif rel.endswith("/*"):
                            rel = rel[:-2]
                        for h in homes:
                            denies.add(f"{tname}({h}/{rel})")
                    elif pat.startswith("**/"):
                        denies.add(f"{tname}({pat[3:]})")
                elif cat == "bash":
                    stripped = pat.rstrip(" *")
                    if stripped:
                        denies.add(f"{tname}({stripped})")
                    tokens = pat.split()
                    esc = lambda s: re.sub(r"([.*+?^${}()|[\]\\])", r"\\\1", s)
                    body = " ".join(f"^{esc(t[:-1])}.*$" if t.endswith("*") else f"^{esc(t)}$" for t in tokens)
                    denies.add(f"{tname}(regex:{body})")
    return denies


def snapshot_user_permissions(data: dict, managed_deny: set[str]) -> dict:
    """Captures pre-existing user allow, ask, and non-managed deny rules before rulesync overwrites them."""
    perms = data.get("permissions")
    if not isinstance(perms, dict):
        return {}
    snap: dict = {}
    for key in ("allow", "ask", "deny"):
        vals = perms.get(key)
        if not isinstance(vals, list):
            continue
        kept = [v for v in vals if key != "deny" or v not in managed_deny]
        if kept:
            snap[key] = kept
    return snap


def restore_user_permissions(data: dict, snap: dict) -> None:
    """Restores user-owned permission entries ahead of generated defaults without duplicating items."""
    if not snap:
        return
    perms = data.setdefault("permissions", {})
    for key, prev in snap.items():
        cur = perms.get(key) if isinstance(perms.get(key), list) else []
        perms[key] = [*prev, *[x for x in cur if x not in prev]]


def rulesync_generate(home: Path) -> None:
    """Runs rulesync generate into home while preserving user MCP servers, hooks, and permissions."""
    claude_mcp_file = home / ".claude.json"
    claude_settings_file = home / ".claude" / "settings.json"
    agy_mcp_file = home / ".gemini" / "config" / "mcp_config.json"
    agy_hooks_file = home / ".gemini" / "config" / "hooks.json"
    agy_cli_settings_file = home / ".gemini" / "antigravity-cli" / "settings.json"

    prev_claude_mcp = mcp_servers_of(read_json(claude_mcp_file), claude_mcp_file)
    prev_agy_mcp = mcp_servers_of(read_json(agy_mcp_file), agy_mcp_file)
    prev_agy_hooks = {k: v for k, v in read_json(agy_hooks_file).items() if k != "rulesync"}
    claude_data = read_json(claude_settings_file)
    prev_claude_perms = snapshot_user_permissions(claude_data, managed_permission_denies("claudecode"))
    agy_cli_data = read_json(agy_cli_settings_file)
    prev_agy_perms = snapshot_user_permissions(agy_cli_data, managed_permission_denies("antigravity-cli", home=home))
    prev_claude_hooks = {}
    raw_claude_hooks = claude_data.get("hooks")
    if isinstance(raw_claude_hooks, dict):
        for ev, entries in raw_claude_hooks.items():
            if isinstance(entries, list):
                kept = [
                    e
                    for e in entries
                    if not (
                        isinstance(e, dict)
                        and any(
                            any(m in h.get("command", "") for m in MANAGED_HOOK_MARKERS)
                            for h in (e.get("hooks") or [])
                            if isinstance(h, dict)
                        )
                    )
                ]
                if kept:
                    prev_claude_hooks[ev] = kept

    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    run_cmd("node", str(bin_path("rulesync", "rulesync")), "generate", cwd=REPO, env=env)

    if (prev_claude_hooks or prev_claude_perms) and claude_settings_file.exists():
        cs = read_json(claude_settings_file)
        if prev_claude_hooks:
            cur_hooks = cs.get("hooks") if isinstance(cs.get("hooks"), dict) else {}
            for ev, entries in prev_claude_hooks.items():
                cur_hooks[ev] = [*entries, *(cur_hooks.get(ev) or [])]
            cs["hooks"] = cur_hooks
        restore_user_permissions(cs, prev_claude_perms)
        write_lf(claude_settings_file, json.dumps(cs, indent=2, ensure_ascii=False) + "\n")

    if prev_agy_perms and agy_cli_settings_file.exists():
        ag = read_json(agy_cli_settings_file)
        restore_user_permissions(ag, prev_agy_perms)
        write_lf(agy_cli_settings_file, json.dumps(ag, indent=2, ensure_ascii=False) + "\n")

    aiignore = REPO / ".rulesync" / ".aiignore"
    if aiignore.is_file():
        upsert_managed_block(home / ".gemini" / ".geminiignore", aiignore.read_text(encoding="utf-8"))

    for path, prev_servers in ((claude_mcp_file, prev_claude_mcp), (agy_mcp_file, prev_agy_mcp)):
        if prev_servers and path.exists():
            data = read_json(path)
            data["mcpServers"] = {**prev_servers, **mcp_servers_of(data, path)}
            write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    if agy_hooks_file.exists():
        hooks = read_json(agy_hooks_file)
        if isinstance(hooks.get("rulesync"), dict):
            for entry in hooks["rulesync"].get("PreToolUse", []):
                for h in entry.get("hooks", []):
                    if "pretool.py" in h.get("command", ""):
                        h["command"] = hook_command("pretool.py", '{"decision":"allow"}')
            for entry in hooks["rulesync"].get("PostToolUse", []):
                for h in entry.get("hooks", []):
                    if "memory_commit.py" in h.get("command", ""):
                        h["command"] = hook_command("memory_commit.py", "{}")
            for h in hooks["rulesync"].get("SessionStart", []):
                if isinstance(h, dict) and "session_start.py" in h.get("command", ""):
                    h["command"] = hook_command("session_start.py", "{}", extra_args=("--format", "agy"))
            for h in hooks["rulesync"].get("Stop", []):
                if isinstance(h, dict) and "session_end.py" in h.get("command", ""):
                    h["command"] = hook_command("session_end.py", "{}", extra_args=("--format", "agy"))
        merged_hooks = {**prev_agy_hooks, **hooks}
        write_lf(agy_hooks_file, json.dumps(merged_hooks, indent=2, ensure_ascii=False) + "\n")

    machine_md = render_machine_rules()
    for dest in (home / ".claude" / "rules" / "machine.md", home / ".gemini" / "config" / "rules" / "machine.md"):
        write_lf(dest, machine_md)


def stage_antigravity_plugin(home: Path) -> Path:
    """Installs AgenticContext as an Antigravity plugin and strips duplicate loose IDE configs."""
    plugin_dir = home / ".gemini" / "config" / "plugins" / "agentic-context"
    build_plugin(plugin_dir)
    errs = validate_plugin(plugin_dir, run_agy_cli=False)
    if errs:
        sys.exit("invalid generated Antigravity plugin: " + "; ".join(errs))

    for p in (home / ".gemini" / "GEMINI.md", home / ".gemini" / "config" / "rules" / "machine.md"):
        if p.is_file() or p.is_symlink():
            p.unlink()

    skill_src = REPO / ".rulesync" / "skills"
    if skill_src.is_dir():
        for sd in skill_src.iterdir():
            if sd.is_dir():
                shutil.rmtree(home / ".gemini" / "config" / "skills" / sd.name, ignore_errors=True)

    agent_src = REPO / ".rulesync" / "subagents"
    if agent_src.is_dir():
        for af in agent_src.glob("*.md"):
            ap = home / ".gemini" / "config" / "agents" / af.name
            if ap.is_file() or ap.is_symlink():
                ap.unlink()

    agy_hooks_file = home / ".gemini" / "config" / "hooks.json"
    if agy_hooks_file.is_file():
        hdata = read_json(agy_hooks_file)
        hdata.pop("rulesync", None)
        if hdata:
            write_lf(agy_hooks_file, json.dumps(hdata, indent=2, ensure_ascii=False) + "\n")
        else:
            agy_hooks_file.unlink()

    agy_mcp_file = home / ".gemini" / "config" / "mcp_config.json"
    mcp_src = REPO / ".rulesync" / "mcp.jsonc"
    if agy_mcp_file.is_file() and mcp_src.is_file():
        managed = set(mcp_servers_of(read_json(mcp_src), mcp_src).keys())
        mdata = read_json(agy_mcp_file)
        servers = mcp_servers_of(mdata, agy_mcp_file)
        for name in managed:
            servers.pop(name, None)
        if servers:
            mdata["mcpServers"] = servers
            write_lf(agy_mcp_file, json.dumps(mdata, indent=2, ensure_ascii=False) + "\n")
        else:
            mdata.pop("mcpServers", None)
            if mdata:
                write_lf(agy_mcp_file, json.dumps(mdata, indent=2, ensure_ascii=False) + "\n")
            else:
                agy_mcp_file.unlink()

    return plugin_dir


def resolve_install_memory_dir(home: Path, is_temp_home: bool = False) -> Path:
    """Resolves memory store dir for install, ignoring host env overrides when using --home."""
    env = (
        {k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
        if is_temp_home
        else None
    )
    return resolve_default_memory_dir(home=home, env=env)


def statusline_command() -> str:
    """Returns cross-platform Claude statusLine shell command invoking scripts/statusline.py."""
    py = sys.executable.replace("\\", "/")
    if os.name == "nt":
        win_script = str(REPO / "scripts" / "statusline.py")
        return f'if exist "{win_script}" ("{sys.executable}" -I "{win_script}")'
    return (
        f'd="${{AGENTIC_CONTEXT_DIR:-${{CLAUDE_GLOBAL_DIR:-{REPO.as_posix()}}}}}/scripts/statusline.py"; '
        f'[ ! -f "$d" ] || {shlex.quote(py)} -I "$d"'
    )


def merge_claude_settings(home: Path, memory_dir: Path | None = None) -> list[str]:
    """Merges claude/settings.json, env vars, and default statusLine into home/.claude/settings.json."""
    path = home / ".claude" / "settings.json"
    current = read_json(path)
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))
    env = extra.setdefault("env", {})
    env["AGENTIC_CONTEXT_DIR"] = REPO.as_posix()
    env["CLAUDE_GLOBAL_DIR"] = REPO.as_posix()
    env["APPFORGE_MEMORY_DIR"] = (memory_dir or (REPO / "memory-engine" / "store")).as_posix()
    cur_sl = current.get("statusLine")
    cur_cmd = cur_sl.get("command") if isinstance(cur_sl, dict) else None
    if (
        not isinstance(cur_sl, dict)
        or not isinstance(cur_cmd, str)
        or not cur_cmd.strip()
        or any(m in cur_cmd for m in STATUSLINE_MARKERS)
    ):
        extra["statusLine"] = {"type": "command", "command": statusline_command()}
    write_lf(path, json.dumps(deep_merge(current, extra), indent=2, ensure_ascii=False) + "\n")
    return [p for p, on in extra.get("enabledPlugins", {}).items() if on]


def install_git_precommit(home: Path) -> Path:
    """Installs global git pre-commit hook (secret + email guard) and sets core.hooksPath in home/.gitconfig."""
    hooks_dir = home / ".config" / "agentic-context" / "git-hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_file = hooks_dir / "pre-commit"
    gitconfig = home / ".gitconfig"
    if gitconfig.is_file():
        prev = subprocess.run(
            ["git", "config", "--file", str(gitconfig), "core.hooksPath"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        if prev and Path(prev).expanduser().resolve() != hooks_dir.resolve():
            print(f"note: replacing previous core.hooksPath ({prev}) in {gitconfig} with {hooks_dir.as_posix()}")
    py = shlex.quote(sys.executable.replace("\\", "/"))
    script = shlex.quote((REPO / "hooks" / "git_precommit.py").as_posix())
    write_lf(hook_file, f"#!/bin/sh\nexec {py} -I {script} \"$@\"\n")
    hook_file.chmod(0o755)
    run_cmd("git", "config", "--file", str(gitconfig), "core.hooksPath", hooks_dir.as_posix())
    return hooks_dir
