"""Rulesync generation, plugin staging, Claude settings, and git hooks."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import (
    STATUSLINE_MARKERS,
    deep_merge,
    mcp_servers_of,
    read_json,
    run_cmd,
    upsert_managed_block,
    write_json,
    write_lf,
)
from agentic.installer.deps import bin_path
from agentic.installer.ecosystem import ensure_mcpls_config, sync_cross_agent_mcps
from agentic.installer.hooks_sync import (
    _merge_codex_user_toml,
    _rewrite_adapter_hooks_file,
    _snapshot_codex_user_mcps,
    clean_retired_customizations,
    ensure_non_empty_json_files,
    managed_permission_denies,
    merge_user_hooks,
    restore_user_permissions,
    rewrite_agy_hooks_file,
    snapshot_user_hooks_map,
    snapshot_user_permissions,
    sync_machine_rules,
)
from agentic.memory.paths import resolve_default_memory_dir
from agentic.plugin import build_plugin, validate_plugin
from agentic.rules_gen import hook_command

__all__ = [
    "_merge_codex_user_toml",
    "_rewrite_adapter_hooks_file",
    "_snapshot_codex_user_mcps",
    "clean_retired_customizations",
    "install_git_precommit",
    "managed_permission_denies",
    "merge_claude_settings",
    "resolve_install_memory_dir",
    "restore_user_permissions",
    "rulesync_generate",
    "snapshot_user_permissions",
    "stage_antigravity_plugin",
    "statusline_command",
]


def _restore_claude_and_agy_perms(
    claude_settings_file: Path,
    agy_cli_settings_file: Path,
    prev_claude_hooks: dict[str, list],
    prev_claude_perms: dict,
    prev_agy_perms: dict,
) -> None:
    if (prev_claude_hooks or prev_claude_perms) and claude_settings_file.exists():
        cs = read_json(claude_settings_file)
        merge_user_hooks(cs, prev_claude_hooks)
        restore_user_permissions(cs, prev_claude_perms)
        write_json(claude_settings_file, cs)
    if prev_agy_perms and agy_cli_settings_file.exists():
        ag = read_json(agy_cli_settings_file)
        restore_user_permissions(ag, prev_agy_perms)
        write_json(agy_cli_settings_file, ag)


def _restore_extra_hooks(extra_hook_files: tuple[tuple[Path, str], ...], prev_extra_hooks: dict[Path, dict[str, list]]) -> None:
    for hf, target_name in extra_hook_files:
        if not hf.is_file():
            continue
        prev_h = prev_extra_hooks.get(hf) or {}
        if prev_h:
            hdata = read_json(hf)
            merge_user_hooks(hdata, prev_h)
            write_json(hf, hdata)
        _rewrite_adapter_hooks_file(hf, target_name)


def rulesync_generate(home: Path) -> None:
    """Runs rulesync generate into home while preserving user MCP servers, hooks, and permissions across 5 agents."""
    claude_mcp = home / ".claude.json"
    claude_settings = home / ".claude" / "settings.json"
    agy_mcp = home / ".gemini" / "config" / "mcp_config.json"
    agy_hooks = home / ".gemini" / "config" / "hooks.json"
    agy_cli_settings = home / ".gemini" / "antigravity-cli" / "settings.json"
    copilot_mcp = home / ".copilot" / "mcp-config.json"
    cursor_mcp = home / ".cursor" / "mcp.json"
    codex_hooks = home / ".codex" / "hooks.json"
    copilot_hooks = (
        home / ".copilot" / "hooks" / "copilot-hooks.json",
        home / ".copilot" / "hooks" / "copilot-ide-hooks.json",
    )
    cursor_hooks = home / ".cursor" / "hooks.json"
    codex_toml = home / ".codex" / "config.toml"

    ensure_non_empty_json_files((
        claude_mcp, claude_settings, agy_mcp, agy_hooks, agy_cli_settings,
        copilot_mcp, cursor_mcp, codex_hooks, *copilot_hooks, cursor_hooks,
    ))

    mcp_files = (claude_mcp, agy_mcp, copilot_mcp, cursor_mcp)
    prev_mcps = {p: mcp_servers_of(read_json(p), p) for p in mcp_files}
    prev_agy_hooks = {k: v for k, v in read_json(agy_hooks).items() if k != "rulesync"}
    prev_claude_perms = snapshot_user_permissions(read_json(claude_settings), managed_permission_denies("claudecode"))
    prev_agy_perms = snapshot_user_permissions(read_json(agy_cli_settings), managed_permission_denies("antigravity-cli", home=home))
    prev_claude_hooks = snapshot_user_hooks_map(claude_settings)
    extra_hook_files = (
        (codex_hooks, "codex"),
        (copilot_hooks[0], "copilot"),
        (copilot_hooks[1], "copilot"),
        (cursor_hooks, "cursor"),
    )
    prev_extra_hooks = {p: snapshot_user_hooks_map(p) for p, _ in extra_hook_files}
    prev_codex_user_mcps = _snapshot_codex_user_mcps(codex_toml)

    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    run_cmd("node", str(bin_path("rulesync", "rulesync")), "generate", cwd=REPO, env=env)

    _restore_claude_and_agy_perms(claude_settings, agy_cli_settings, prev_claude_hooks, prev_claude_perms, prev_agy_perms)
    aiignore = REPO / ".rulesync" / ".aiignore"
    if aiignore.is_file():
        upsert_managed_block(home / ".gemini" / ".geminiignore", aiignore.read_text(encoding="utf-8"))
    for path, prev_servers in prev_mcps.items():
        if prev_servers and path.exists():
            data = read_json(path)
            data["mcpServers"] = {**prev_servers, **mcp_servers_of(data, path)}
            write_json(path, data)
    _restore_extra_hooks(extra_hook_files, prev_extra_hooks)
    rewrite_agy_hooks_file(agy_hooks, prev_agy_hooks)
    sync_machine_rules(home)

    bin_dir = home / ".local" / "bin"
    if prev_codex_user_mcps and codex_toml.is_file():
        _merge_codex_user_toml(codex_toml, prev_codex_user_mcps)
    ensure_mcpls_config(home, bin_dir)
    sync_cross_agent_mcps(home, bin_dir)
    clean_retired_customizations(home)


def _remove_loose_agy_files(home: Path) -> None:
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


def stage_antigravity_plugin(home: Path) -> Path:
    """Installs AgenticContext as an Antigravity plugin and strips duplicate loose IDE configs."""
    plugin_dir = home / ".gemini" / "config" / "plugins" / "agentic-context"
    build_plugin(plugin_dir)
    errs = validate_plugin(plugin_dir, run_agy_cli=False)
    if errs:
        sys.exit("invalid generated Antigravity plugin: " + "; ".join(errs))

    _remove_loose_agy_files(home)

    agy_hooks_file = home / ".gemini" / "config" / "hooks.json"
    if agy_hooks_file.is_file():
        hdata = read_json(agy_hooks_file)
        hdata.pop("rulesync", None)
        write_json(agy_hooks_file, hdata) if hdata else agy_hooks_file.unlink()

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
            write_json(agy_mcp_file, mdata)
        else:
            mdata.pop("mcpServers", None)
            write_json(agy_mcp_file, mdata) if mdata else agy_mcp_file.unlink()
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


def merge_claude_settings(home: Path, memory_dir: Path | None = None, env_vars: dict[str, str] | None = None) -> list[str]:
    """Merges claude/settings.json, env vars, and default statusLine into home/.claude/settings.json."""
    path = home / ".claude" / "settings.json"
    current = read_json(path)
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))
    env = extra.setdefault("env", {})
    if env_vars:
        for k in ("AGENTIC_CONTEXT_DIR", "CLAUDE_GLOBAL_DIR", "APPFORGE_MEMORY_DIR", "AGENTIC_LOCAL_GUARDS_FILE"):
            val = env_vars.get(k)
            if val:
                env[k] = Path(val).as_posix()
        env.setdefault("AGENTIC_CONTEXT_DIR", REPO.as_posix())
        env.setdefault("CLAUDE_GLOBAL_DIR", env["AGENTIC_CONTEXT_DIR"])
        env.setdefault("APPFORGE_MEMORY_DIR", (memory_dir or (REPO / "memory-engine" / "store")).as_posix())
    else:
        env["AGENTIC_CONTEXT_DIR"] = REPO.as_posix()
        env["CLAUDE_GLOBAL_DIR"] = REPO.as_posix()
        env["APPFORGE_MEMORY_DIR"] = (memory_dir or (REPO / "memory-engine" / "store")).as_posix()
    cur_sl = current.get("statusLine")
    cur_cmd = cur_sl.get("command") if isinstance(cur_sl, dict) else None
    if not isinstance(cur_sl, dict) or not isinstance(cur_cmd, str) or not cur_cmd.strip() or any(m in cur_cmd for m in STATUSLINE_MARKERS):
        extra["statusLine"] = {"type": "command", "command": statusline_command()}
    merged = deep_merge(current, extra)
    hooks = merged.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        hooks = {}
        merged["hooks"] = hooks
    wt_cmd = hook_command("worktree_setup.py", "{}")
    tc_cmd = hook_command("verify_stop.py", "{}", extra_args=("--format", "claude"))
    for ev_name, marker, handler in (
        ("WorktreeCreate", "worktree_setup.py", {"hooks": [{"type": "command", "command": wt_cmd, "timeout": 10}]}),
        ("TaskCompleted", "verify_stop.py", {"hooks": [{"type": "command", "command": tc_cmd, "timeout": 60}]}),
    ):
        entries = hooks.get(ev_name) if isinstance(hooks.get(ev_name), list) else []
        kept = [
            e for e in entries
            if not (isinstance(e, dict) and any(marker in str(h.get("command") or "") for h in (e.get("hooks") or []) if isinstance(h, dict)))
        ]
        hooks[ev_name] = [*kept, handler]
    write_json(path, merged)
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
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        if prev and Path(prev).expanduser().resolve() != hooks_dir.resolve():
            print(f"note: replacing previous core.hooksPath ({prev}) in {gitconfig} with {hooks_dir.as_posix()}")
    py = shlex.quote(sys.executable.replace("\\", "/"))
    script = shlex.quote((REPO / "hooks" / "git_precommit.py").as_posix())
    write_lf(hook_file, f"#!/bin/sh\nexec {py} -I {script} \"$@\"\n")
    hook_file.chmod(0o755)
    run_cmd("git", "config", "--file", str(gitconfig), "core.hooksPath", hooks_dir.as_posix())
    return hooks_dir
