"""Reverts AgenticContext configs, env/profile blocks, launchers, tools, caches, and plugins."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from agentic import REPO
from agentic.common import (
    ENV_KEYS,
    LAUNCHER_NAMES,
    MANAGED_HOOK_MARKERS,
    MANIFEST_REL,
    STATUSLINE_MARKERS,
    TOOL_NAMES,
    mcp_servers_of,
    out_cmd,
    read_json,
    remove_if_empty,
    strip_managed_block,
    write_lf,
)
from agentic.installer.config import managed_permission_denies


def clean_claude_settings(home: Path) -> None:
    """Removes AgenticContext-managed env, deny permissions, hooks, plugins, and statusLine from Claude settings."""
    path = home / ".claude" / "settings.json"
    if not path.is_file():
        return
    data = read_json(path)
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))

    if isinstance(data.get("env"), dict):
        for k in (*ENV_KEYS, *extra.get("env", {}).keys()):
            if k in ENV_KEYS or data["env"].get(k) == extra.get("env", {}).get(k):
                data["env"].pop(k, None)
        if not data["env"]:
            data.pop("env", None)

    if data.get("enableArtifact") is False and extra.get("enableArtifact") is False:
        data.pop("enableArtifact", None)

    if isinstance(data.get("permissions"), dict) and isinstance(data["permissions"].get("deny"), list):
        managed_deny = set(extra.get("permissions", {}).get("deny", [])) | managed_permission_denies("claudecode")
        data["permissions"]["deny"] = [x for x in data["permissions"]["deny"] if x not in managed_deny]
        if not data["permissions"]["deny"]:
            data["permissions"].pop("deny", None)
        if not data["permissions"]:
            data.pop("permissions", None)

    for key in ("skillOverrides", "enabledPlugins"):
        if isinstance(data.get(key), dict):
            for k in extra.get(key, {}):
                data[key].pop(k, None)
            if not data[key]:
                data.pop(key, None)

    if isinstance(data.get("hooks"), dict):
        for event in list(data["hooks"].keys()):
            entries = data["hooks"][event]
            if not isinstance(entries, list):
                continue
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
                data["hooks"][event] = kept
            else:
                data["hooks"].pop(event, None)
        if not data["hooks"]:
            data.pop("hooks", None)

    sl = data.get("statusLine")
    sl_cmd = sl.get("command") if isinstance(sl, dict) else None
    if isinstance(sl_cmd, str) and any(m in sl_cmd for m in STATUSLINE_MARKERS):
        data.pop("statusLine", None)

    if not data or set(data.keys()) <= {"$schema"}:
        path.unlink()
    else:
        write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def clean_mcp_file(path: Path, managed_servers: list[str] | tuple[str, ...]) -> None:
    """Removes AgenticContext-managed MCP server entries while preserving user servers and extra keys."""
    if not path.is_file():
        return
    data = read_json(path)
    servers = mcp_servers_of(data, path)
    if servers:
        for name in managed_servers:
            servers.pop(name, None)
        if servers:
            data["mcpServers"] = servers
        else:
            data.pop("mcpServers", None)
    if not data:
        path.unlink()
    else:
        write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def clean_agy_hooks(home: Path) -> None:
    """Removes the rulesync hook block from Antigravity hooks.json while preserving user hooks."""
    path = home / ".gemini" / "config" / "hooks.json"
    if not path.is_file():
        return
    data = read_json(path)
    data.pop("rulesync", None)
    if not data:
        path.unlink()
    else:
        write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def clean_agy_cli_settings(home: Path) -> None:
    """Removes AgenticContext-managed deny entries from Antigravity CLI settings.json."""
    path = home / ".gemini" / "antigravity-cli" / "settings.json"
    if not path.is_file():
        return
    data = read_json(path)
    managed_deny = managed_permission_denies("antigravity-cli", home=home)
    if isinstance(data.get("permissions"), dict) and isinstance(data["permissions"].get("deny"), list):
        data["permissions"]["deny"] = [x for x in data["permissions"]["deny"] if x not in managed_deny]
        if not data["permissions"]["deny"]:
            data["permissions"].pop("deny", None)
        if not data["permissions"]:
            data.pop("permissions", None)
    if not data:
        path.unlink()
        remove_if_empty(path.parent)
    else:
        write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def clean_rules_and_skills(home: Path) -> None:
    """Removes generated rules, skills, subagents, .geminiignore managed block, and Antigravity plugin."""
    for rel in (
        Path(".claude") / "CLAUDE.md",
        Path(".claude") / "rules" / "machine.md",
        Path(".gemini") / "GEMINI.md",
        Path(".gemini") / "config" / "rules" / "machine.md",
    ):
        p = home / rel
        if p.is_file() or p.is_symlink():
            p.unlink()
        remove_if_empty(p.parent)

    gem_ignore = home / ".gemini" / ".geminiignore"
    if gem_ignore.is_file():
        strip_managed_block(gem_ignore)
        if not gem_ignore.read_text(encoding="utf-8").strip():
            gem_ignore.unlink()
            remove_if_empty(gem_ignore.parent)

    skill_names = [p.name for p in (REPO / ".rulesync" / "skills").iterdir() if p.is_dir()]
    for root in (
        home / ".claude" / "skills",
        home / ".gemini" / "config" / "skills",
        home / ".gemini" / "antigravity-cli" / "skills",
    ):
        for name in skill_names:
            shutil.rmtree(root / name, ignore_errors=True)
        remove_if_empty(root)

    agent_dir = REPO / ".rulesync" / "subagents"
    agent_names = [p.name for p in agent_dir.glob("*.md")] if agent_dir.is_dir() else []
    for root in (home / ".claude" / "agents", home / ".gemini" / "config" / "agents"):
        for name in agent_names:
            p = root / name
            if p.is_file() or p.is_symlink():
                p.unlink()
        remove_if_empty(root)

    plug_dir = home / ".gemini" / "config" / "plugins" / "agentic-context"
    if plug_dir.exists():
        shutil.rmtree(plug_dir, ignore_errors=True)
        remove_if_empty(plug_dir.parent)


def clean_env(home: Path, manifest: dict) -> None:
    """Reverts AgenticContext env vars / PATH entries from shell profiles or Windows user env."""
    if os.name == "nt":
        bin_dir = str(home / ".local" / "bin")
        ps_lines = [f"[Environment]::SetEnvironmentVariable('{k}', $null, 'User')" for k in ENV_KEYS]
        ps_lines.append(
            f"$p=[Environment]::GetEnvironmentVariable('Path','User'); "
            f"if ($p) {{ $n=($p -split ';' | Where-Object {{ $_ -and $_ -ne '{bin_dir}' }}) -join ';'; "
            f"[Environment]::SetEnvironmentVariable('Path', $n, 'User') }}"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", "; ".join(ps_lines)], check=False)
        return

    profiles = [home / ".zshrc", home / ".bashrc"]
    prof = manifest.get("shell_profile")
    if prof:
        p = Path(prof).resolve()
        if home.resolve() in p.parents and p not in profiles:
            profiles.append(p)
    for profile in profiles:
        strip_managed_block(profile)


def clean_bins_and_caches(home: Path, manifest: dict, keep_tools: bool) -> None:
    """Removes launchers and cached opengrep rules, plus rtk/trivy/opengrep unless keep_tools=True."""
    bin_dir = home / ".local" / "bin"
    candidates: set[str] = set()
    for name in LAUNCHER_NAMES:
        candidates.update((name, f"{name}.cmd"))
    if not keep_tools:
        for name in TOOL_NAMES:
            candidates.update((name, f"{name}.exe"))
    for name in manifest.get("bin_files", []):
        if isinstance(name, str) and Path(name).name == name:
            if keep_tools and Path(name).stem in TOOL_NAMES:
                continue
            candidates.add(name)
    for name in candidates:
        p = bin_dir / name
        if p.is_file() or p.is_symlink():
            p.unlink()

    cache_dirs = [home / ".cache" / "agentic-context", home / ".cache" / "claude-global"]
    for c in manifest.get("cache_dirs", []):
        p = Path(c).resolve()
        if home.resolve() in p.parents and p not in cache_dirs:
            cache_dirs.append(p)
    for d in cache_dirs:
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            if d.parent.name in ("agentic-context", "claude-global"):
                remove_if_empty(d.parent)


def clean_git_hook(home: Path) -> None:
    """Unsets core.hooksPath only when it points to AgenticContext's hook dir, and deletes that dir."""
    hooks_dir = (home / ".config" / "agentic-context" / "git-hooks").resolve()
    gitconfig = home / ".gitconfig"
    if gitconfig.is_file():
        r = subprocess.run(["git", "config", "--file", str(gitconfig), "core.hooksPath"], capture_output=True, text=True, check=False)
        cur = r.stdout.strip()
        if r.returncode == 0 and cur and Path(cur).expanduser().resolve() == hooks_dir:
            subprocess.run(["git", "config", "--file", str(gitconfig), "--unset", "core.hooksPath"], check=False)
    if hooks_dir.exists():
        shutil.rmtree(hooks_dir, ignore_errors=True)
        remove_if_empty(hooks_dir.parent)


def clean_claude_plugins(manifest: dict) -> None:
    """Uninstalls Claude plugins recorded in the manifest or enabled in claude/settings.json."""
    if not shutil.which("claude"):
        return
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))
    targets = manifest.get("claude_plugins") or [p for p, on in extra.get("enabledPlugins", {}).items() if on]
    if not targets:
        return
    installed = out_cmd("claude", "plugin", "list")
    for p in targets:
        if p in installed:
            subprocess.run(["claude", "plugin", "uninstall", p], check=False)


def run_uninstall(home: Path, custom_home: bool, keep_node_modules: bool, keep_tools: bool, keep_manifest: bool) -> None:
    """Orchestrates full AgenticContext uninstallation while preserving user-owned configs."""
    manifest_path = home / MANIFEST_REL
    manifest = read_json(manifest_path) if manifest_path.is_file() else {}
    managed_mcp = list(mcp_servers_of(read_json(REPO / ".rulesync" / "mcp.jsonc"), REPO / ".rulesync" / "mcp.jsonc").keys())

    if not custom_home:
        clean_claude_plugins(manifest)
    clean_claude_settings(home)
    clean_agy_cli_settings(home)
    clean_mcp_file(home / ".claude.json", managed_mcp)
    clean_mcp_file(home / ".gemini" / "config" / "mcp_config.json", managed_mcp)
    clean_agy_hooks(home)
    clean_rules_and_skills(home)
    clean_git_hook(home)
    if os.name != "nt" or not custom_home:
        clean_env(home, manifest)
    clean_bins_and_caches(home, manifest, keep_tools)

    if not custom_home and not keep_node_modules:
        shutil.rmtree(REPO / "node_modules", ignore_errors=True)
    if not keep_manifest and manifest_path.is_file():
        manifest_path.unlink()
        remove_if_empty(manifest_path.parent)
