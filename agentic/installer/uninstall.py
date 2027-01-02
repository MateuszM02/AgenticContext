"""Reverts AgenticContext configs, env/profile blocks, launchers, tools, caches, and plugins."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import (
    ENV_KEYS,
    LAUNCHER_NAMES,
    MANAGED_HOOK_MARKERS,
    MANAGED_MCP_NAMES,
    MANIFEST_REL,
    STATUSLINE_MARKERS,
    TOOL_NAMES,
    mcp_servers_of,
    read_json,
    remove_if_empty,
    strip_managed_block,
    write_json,
)
from agentic.installer.cli_meta import clean_completions
from agentic.installer.config import clean_retired_customizations, managed_permission_denies
from agentic.installer.ecosystem import strip_codex_mcp_block


def _clean_claude_env_and_plugins(data: dict, extra: dict) -> None:
    if isinstance(data.get("env"), dict):
        for k in (*ENV_KEYS, *extra.get("env", {}).keys()):
            if k in ENV_KEYS or data["env"].get(k) == extra.get("env", {}).get(k):
                data["env"].pop(k, None)
        if not data["env"]:
            data.pop("env", None)
    if data.get("enableArtifact") is False and extra.get("enableArtifact") is False:
        data.pop("enableArtifact", None)
    for key in ("skillOverrides", "enabledPlugins"):
        if isinstance(data.get(key), dict):
            for k in extra.get(key, {}):
                data[key].pop(k, None)
            if not data[key]:
                data.pop(key, None)


def _clean_claude_hooks_and_perms(data: dict, extra: dict) -> None:
    if isinstance(data.get("permissions"), dict) and isinstance(data["permissions"].get("deny"), list):
        managed_deny = set(extra.get("permissions", {}).get("deny", [])) | managed_permission_denies("claudecode")
        data["permissions"]["deny"] = [x for x in data["permissions"]["deny"] if x not in managed_deny]
        if not data["permissions"]["deny"]:
            data["permissions"].pop("deny", None)
        if not data["permissions"]:
            data.pop("permissions", None)
    if isinstance(data.get("hooks"), dict):
        for event, entries in list(data["hooks"].items()):
            if not isinstance(entries, list):
                continue
            kept = [
                e for e in entries
                if not (isinstance(e, dict) and any(
                    any(m in h.get("command", "") for m in MANAGED_HOOK_MARKERS)
                    for h in (e.get("hooks") or []) if isinstance(h, dict)
                ))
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


def clean_claude_settings(home: Path) -> None:
    """Removes AgenticContext-managed env, deny permissions, hooks, plugins, and statusLine from Claude settings."""
    path = home / ".claude" / "settings.json"
    if not path.is_file():
        return
    data = read_json(path)
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))
    _clean_claude_env_and_plugins(data, extra)
    _clean_claude_hooks_and_perms(data, extra)
    if not data or set(data.keys()) <= {"$schema"}:
        path.unlink()
    else:
        write_json(path, data)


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
        write_json(path, data)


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
        write_json(path, data)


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
        write_json(path, data)


def clean_hooks_file(path: Path) -> None:
    """Removes AgenticContext-managed hook entries from Codex, Copilot, or Cursor hooks JSON."""
    if not path.is_file():
        return
    data = read_json(path)
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return
    for event in list(hooks.keys()):
        entries = hooks[event]
        if not isinstance(entries, list):
            continue
        kept = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            if isinstance(e.get("hooks"), list):
                is_managed = any(
                    any(m in h.get("command", "") for m in MANAGED_HOOK_MARKERS)
                    for h in e["hooks"]
                    if isinstance(h, dict)
                )
            else:
                is_managed = any(m in str(e.get("command", "")) for m in MANAGED_HOOK_MARKERS)
            if not is_managed:
                kept.append(e)
        if kept:
            hooks[event] = kept
        else:
            hooks.pop(event, None)
    if not hooks:
        data.pop("hooks", None)
    if not data or set(data.keys()) <= {"version"}:
        path.unlink()
        remove_if_empty(path.parent)
    else:
        write_json(path, data)


def _clean_deployed_agents_and_skills(home: Path) -> None:
    skill_names = [p.name for p in (REPO / ".rulesync" / "skills").iterdir() if p.is_dir()]
    for root in (
        home / ".claude" / "skills",
        home / ".gemini" / "config" / "skills",
        home / ".gemini" / "antigravity-cli" / "skills",
        home / ".agents" / "skills",
        home / ".copilot" / "skills",
        home / ".cursor" / "skills",
    ):
        for name in skill_names:
            shutil.rmtree(root / name, ignore_errors=True)
        remove_if_empty(root)

    agent_dir = REPO / ".rulesync" / "subagents"
    agent_names = [p.name for p in agent_dir.glob("*.md")] if agent_dir.is_dir() else []
    for root in (
        home / ".claude" / "agents",
        home / ".gemini" / "config" / "agents",
        home / ".copilot" / "agents",
        home / ".cursor" / "agents",
    ):
        for name in agent_names:
            for cand in (root / name, root / name.replace(".md", ".agent.md")):
                if cand.is_file() or cand.is_symlink():
                    cand.unlink()
        remove_if_empty(root)

    codex_agents = home / ".codex" / "agents"
    for name in agent_names:
        p = codex_agents / name.replace(".md", ".toml")
        if p.is_file() or p.is_symlink():
            p.unlink()
    remove_if_empty(codex_agents)


def clean_rules_and_skills(home: Path) -> None:
    """Removes generated rules, skills, subagents, .geminiignore managed block, and managed Antigravity plugins."""
    for rel in (
        Path(".claude") / "CLAUDE.md",
        Path(".claude") / "rules" / "machine.md",
        Path(".gemini") / "GEMINI.md",
        Path(".gemini") / "config" / "rules" / "machine.md",
        Path(".codex") / "AGENTS.md",
        Path(".copilot") / "copilot-instructions.md",
        Path(".copilot") / "instructions" / "machine.instructions.md",
        Path(".cursor") / "rules" / "global.mdc",
        Path(".cursor") / "rules" / "machine.mdc",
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

    clean_retired_customizations(home)
    _clean_deployed_agents_and_skills(home)
    from agentic.extensions.manager import remove_extension_customizations
    from agentic.extensions.registry import EXTENSIONS

    for spec in EXTENSIONS:
        remove_extension_customizations(spec.id, home)
    shutil.rmtree(home / ".local" / "share" / "agentic-context" / "extensions", ignore_errors=True)
    shutil.rmtree(home / ".local" / "share" / "agentic-context" / "node", ignore_errors=True)

    codex_rules = home / ".codex" / "rules" / "rulesync.rules"
    if codex_rules.is_file() or codex_rules.is_symlink():
        codex_rules.unlink()
        remove_if_empty(codex_rules.parent)

    for managed_plug in ("agentic-context", "cbm", "fast-anything", "egm"):
        plug_dir = home / ".gemini" / "config" / "plugins" / managed_plug
        if plug_dir.exists():
            shutil.rmtree(plug_dir, ignore_errors=True)
    remove_if_empty(home / ".gemini" / "config" / "plugins")

    mcpls_cfg = home / ".config" / "mcpls" / "mcpls.toml"
    if mcpls_cfg.is_file():
        try:
            txt = mcpls_cfg.read_text(encoding="utf-8", errors="replace")
            if not re.search(r"(?m)^#\s*user-managed\s*$", txt):
                mcpls_cfg.unlink()
                remove_if_empty(mcpls_cfg.parent)
        except OSError:
            pass


def clean_env(home: Path, manifest: dict) -> None:
    """Reverts AgenticContext env vars / PATH entries from shell profiles or Windows user env."""
    if os.name == "nt":
        bin_dir = str(home / ".local" / "bin").replace("'", "''")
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
        if keep_tools and name == "web-research":
            continue
        candidates.update((name, f"{name}.cmd"))
    if not keep_tools:
        for name in TOOL_NAMES:
            candidates.update((name, f"{name}.exe"))
    for name in manifest.get("bin_files", []):
        if isinstance(name, str) and Path(name).name == name:
            if keep_tools and (Path(name).stem in TOOL_NAMES or Path(name).stem == "web-research"):
                continue
            candidates.add(name)
    for name in candidates:
        p = bin_dir / name
        if p.is_file() or p.is_symlink():
            p.unlink()

    wr_venv = home / ".local" / "share" / "agentic-context" / "web-research-venv"
    if not keep_tools and wr_venv.exists():
        shutil.rmtree(wr_venv, ignore_errors=True)
        remove_if_empty(wr_venv.parent)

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
    targets = (
        manifest["claude_plugins"]
        if "claude_plugins" in manifest
        else [p for p, on in extra.get("enabledPlugins", {}).items() if on]
    )
    if not targets:
        return
    claude_exe = shutil.which("claude")
    if not claude_exe:
        return
    installed = subprocess.run([claude_exe, "plugin", "list"], capture_output=True, text=True, check=False)
    if installed.returncode != 0:
        return
    for p in targets:
        if p in installed.stdout:
            subprocess.run([claude_exe, "plugin", "uninstall", p], check=False)


def clean_optional_clis(manifest: dict, keep_tools: bool) -> None:
    """Uninstalls npm/uv/brew optional CLIs recorded in install-manifest.json unless keep_tools=True."""
    if keep_tools:
        return
    npm_pkgs = {"fast-anything": "@el4cteo/fast-anything", "agent-browser": "agent-browser"}
    uv_pkgs = {"skillspector", "ruff", "sqlite-utils", "ast-grep-cli", "mcp2cli"}
    brew_pkgs = {"actionlint", "hurl"}
    npm_exe, uv_exe, brew_exe = shutil.which("npm"), shutil.which("uv"), shutil.which("brew")
    for name in manifest.get("optional_clis", []):
        if name in npm_pkgs and npm_exe:
            subprocess.run([npm_exe, "uninstall", "-g", npm_pkgs[name]], check=False)
        elif name in uv_pkgs and uv_exe:
            subprocess.run([uv_exe, "tool", "uninstall", name], check=False)
        elif name in brew_pkgs and brew_exe:
            subprocess.run([brew_exe, "uninstall", name], check=False)


def clean_repo_pycache() -> None:
    """Removes __pycache__ directories inside AgenticContext source and skill folders."""
    for sub in ("agentic", "hooks", "scripts", ".rulesync/skills"):
        root = REPO / sub
        if not root.is_dir():
            continue
        for cache in list(root.rglob("__pycache__")):
            shutil.rmtree(cache, ignore_errors=True)


def _clean_vscode_mcps(home: Path, managed_mcp: list[str]) -> None:
    from agentic.tools_mgr import _TOOL_CATALOG, _toggle_vscode_mcp

    eff_bin = home / ".local" / "bin"
    for name in managed_mcp:
        if name in _TOOL_CATALOG:
            _toggle_vscode_mcp(name, False, home, eff_bin)


def run_uninstall(home: Path, custom_home: bool, keep_node_modules: bool, keep_tools: bool, keep_manifest: bool) -> None:
    """Orchestrates full AgenticContext uninstallation while preserving user-owned configs."""
    manifest_path = home / MANIFEST_REL
    manifest: dict = {}
    if manifest_path.is_file():
        try:
            manifest = read_json(manifest_path)
        except (SystemExit, OSError, ValueError):
            print(f"warning: ignoring corrupt install manifest at {manifest_path}")
            manifest = {}
    managed_mcp = list(
        dict.fromkeys([
            *mcp_servers_of(read_json(REPO / ".rulesync" / "mcp.jsonc"), REPO / ".rulesync" / "mcp.jsonc").keys(),
            *MANAGED_MCP_NAMES,
        ])
    )

    def _safe_clean(label: str, fn, *fargs) -> None:
        try:
            fn(*fargs)
        except (SystemExit, OSError, ValueError) as exc:
            print(f"warning: skipped {label} due to error: {exc}", file=sys.stderr)

    if not custom_home:
        _safe_clean("claude plugins", clean_claude_plugins, manifest)
    _safe_clean(".claude/settings.json", clean_claude_settings, home)
    _safe_clean(".gemini/antigravity-cli/settings.json", clean_agy_cli_settings, home)
    for rel in (".claude.json", ".gemini/config/mcp_config.json", ".copilot/mcp-config.json", ".cursor/mcp.json"):
        _safe_clean(rel, clean_mcp_file, home / rel, managed_mcp)
    _safe_clean(".codex/config.toml", strip_codex_mcp_block, home / ".codex" / "config.toml", managed_mcp)
    _safe_clean("vscode mcp.json", _clean_vscode_mcps, home, managed_mcp)
    _safe_clean("agy hooks", clean_agy_hooks, home)
    for rel in (".codex/hooks.json", ".copilot/hooks/copilot-hooks.json", ".copilot/hooks/copilot-ide-hooks.json", ".cursor/hooks.json"):
        _safe_clean(rel, clean_hooks_file, home / rel)
    clean_rules_and_skills(home)
    from agentic.common import strip_managed_block

    strip_managed_block(home / ".codex" / "config.toml", start="# >>> AgenticContext Ext MCP >>>", end="# <<< AgenticContext Ext MCP <<<")
    clean_git_hook(home)
    if os.name != "nt" or not custom_home:
        clean_env(home, manifest)
    clean_completions(home)
    clean_bins_and_caches(home, manifest, keep_tools)
    if not custom_home:
        clean_optional_clis(manifest, keep_tools)
        clean_repo_pycache()

    if not custom_home and not keep_node_modules:
        shutil.rmtree(REPO / "node_modules", ignore_errors=True)
    if not keep_manifest and manifest_path.is_file():
        manifest_path.unlink()
        remove_if_empty(manifest_path.parent)
