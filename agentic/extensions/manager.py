"""Lifecycle manager for installing, syncing, and removing AgenticContext extensions across 5 agents."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from agentic import REPO
from agentic.common import (
    MANIFEST_REL,
    mcp_servers_of,
    read_json,
    remove_if_empty,
    run_cmd,
    write_json,
)
from agentic.extensions.registry import EXT_BY_ID, ExtensionSpec, validate_extension_ids
from agentic.installer.deps import bin_path, ensure_tool
from agentic.installer.ecosystem import (
    ensure_antigravity_disabled_plugins,
    ensure_web_research,
)
from agentic.installer.env import launcher

_RULESYNC_TARGETS = (
    "claudecode",
    "antigravity-ide",
    "antigravity-cli",
    "codexcli",
    "copilot",
    "copilotcli",
    "cursor",
)
_SKILL_HOMES = (
    Path(".claude") / "skills",
    Path(".gemini") / "config" / "skills",
    Path(".gemini") / "antigravity-cli" / "skills",
    Path(".agents") / "skills",
    Path(".copilot") / "skills",
    Path(".cursor") / "skills",
)
_AGENT_HOMES = (
    Path(".claude") / "agents",
    Path(".gemini") / "config" / "agents",
    Path(".copilot") / "agents",
    Path(".cursor") / "agents",
)
_JSON_MCP_FILES = (
    Path(".claude.json"),
    Path(".gemini") / "config" / "mcp_config.json",
    Path(".copilot") / "mcp-config.json",
    Path(".cursor") / "mcp.json",
)
_OPTIONAL_CLI_SPECS: dict[str, tuple[str, list[str]]] = {
    "fast-anything": ("fast-anything", ["npm", "install", "-g", "@el4cteo/fast-anything"]),
    "agent-browser": ("agent-browser", ["npm", "install", "-g", "agent-browser"]),
    "skillspector": ("skillspector", ["uv", "tool", "install", "git+https://github.com/NVIDIA/skillspector.git"]),
    "sqlite-utils": ("sqlite-utils", ["uv", "tool", "install", "sqlite-utils"]),
    "sg": ("sg", ["uv", "tool", "install", "ast-grep-cli"]),
    "mcp2cli": ("mcp2cli", ["uv", "tool", "install", "mcp2cli"]),
    "actionlint": ("actionlint", ["brew", "install", "actionlint"]),
    "hurl": ("hurl", ["brew", "install", "hurl"]),
}
_OPTIONAL_UNINSTALL_PKGS: dict[str, tuple[str, str]] = {
    "fast-anything": ("npm", "@el4cteo/fast-anything"),
    "agent-browser": ("npm", "agent-browser"),
    "skillspector": ("uv", "skillspector"),
    "sqlite-utils": ("uv", "sqlite-utils"),
    "sg": ("uv", "ast-grep-cli"),
    "mcp2cli": ("uv", "mcp2cli"),
    "actionlint": ("brew", "actionlint"),
    "hurl": ("brew", "hurl"),
}


def get_installed_extensions(home: Path) -> list[str]:
    """Reads the installed extension ID list from install-manifest.json."""
    try:
        data = read_json(home / MANIFEST_REL)
    except SystemExit:
        return []
    raw = data.get("extensions")
    if not isinstance(raw, list):
        return []
    return sorted({str(x) for x in raw if str(x) in EXT_BY_ID})


def set_installed_extensions(home: Path, ext_ids: list[str] | set[str]) -> Path:
    """Overwrites the exact `extensions` list in install-manifest.json (supports removals)."""
    path = home / MANIFEST_REL
    try:
        data = read_json(path)
    except SystemExit:
        data = {}
    data["extensions"] = sorted({eid for eid in ext_ids if eid in EXT_BY_ID})
    write_json(path, data)
    return path


def _copy_ext_customizations(ext_ids: list[str], stage: Path, repo: Path) -> bool:
    has_any = False
    for eid in ext_ids:
        ext_root = repo / "extensions" / eid
        skills_dir = ext_root / "skills"
        if skills_dir.is_dir():
            for sd in sorted(skills_dir.iterdir()):
                if sd.is_dir() and (sd / "SKILL.md").is_file():
                    shutil.copytree(
                        sd,
                        stage / ".rulesync" / "skills" / sd.name,
                        dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"),
                    )
                    has_any = True
        agents_dir = ext_root / "subagents"
        if agents_dir.is_dir():
            for af in sorted(agents_dir.glob("*.md")):
                dest = stage / ".rulesync" / "subagents" / af.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(af, dest)
                has_any = True
    return has_any


def deploy_extension_customizations(ext_ids: list[str], home: Path, *, repo: Path = REPO) -> bool:
    """Compiles extension skills & subagents into all 5 agent homes via staged rulesync generate."""
    if not ext_ids:
        return False
    with tempfile.TemporaryDirectory() as td:
        stage = Path(td)
        if not _copy_ext_customizations(ext_ids, stage, repo):
            return False
        write_json(stage / "rulesync.jsonc", {
            "global": True,
            "targets": list(_RULESYNC_TARGETS),
            "features": ["skills", "subagents"],
            "delete": False,
        })
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
        run_cmd("node", str(bin_path("rulesync", "rulesync")), "generate", cwd=stage, env=env)
    return True


def _apply_ext_mcps(spec: ExtensionSpec, home: Path) -> None:
    if not spec.mcp_servers:
        return
    for rel in _JSON_MCP_FILES:
        path = home / rel
        if not path.parent.is_dir() and not path.exists():
            continue
        data = read_json(path)
        servers = dict(mcp_servers_of(data, path))
        for name, cfg in spec.mcp_servers.items():
            if rel.as_posix().startswith(".gemini/") and isinstance(cfg, dict) and cfg.get("url"):
                servers[name] = {"serverUrl": cfg["url"], **({"headers": cfg["headers"]} if cfg.get("headers") else {})}
            else:
                servers[name] = dict(cfg)
        data["mcpServers"] = servers
        write_json(path, data)
    codex_toml = home / ".codex" / "config.toml"
    if (home / ".codex").is_dir() or codex_toml.is_file():
        import re as _re

        raw = codex_toml.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n") if codex_toml.is_file() else ""
        existing_block = ""
        m_blk = _re.search(r"# >>> AgenticContext Ext MCP >>>\n(.*?)\n# <<< AgenticContext Ext MCP <<<", raw, _re.S)
        if m_blk:
            existing_block = m_blk.group(1).strip()
        lines: list[str] = [existing_block, ""] if existing_block else []
        added_any = False
        for name, cfg in spec.mcp_servers.items():
            if f"[mcp_servers.{name}]" in raw or f'[mcp_servers."{name}"]' in raw:
                continue
            lines.append(f"[mcp_servers.{name}]")
            if cfg.get("url"):
                lines.append(f"url = {json.dumps(cfg['url'])}")
            lines.append("")
            added_any = True
        if added_any:
            from agentic.common import upsert_managed_block

            upsert_managed_block(codex_toml, "\n".join(lines), start="# >>> AgenticContext Ext MCP >>>", end="# <<< AgenticContext Ext MCP <<<")


def _remove_ext_mcps(spec: ExtensionSpec, home: Path) -> None:
    names = list(spec.mcp_servers.keys()) + list(spec.opt_in_mcps)
    if not names:
        return
    for rel in _JSON_MCP_FILES:
        path = home / rel
        if not path.is_file():
            continue
        data = read_json(path)
        servers = mcp_servers_of(data, path)
        changed = False
        for name in names:
            if name in servers:
                servers.pop(name, None)
                changed = True
        if changed:
            if servers:
                data["mcpServers"] = servers
            else:
                data.pop("mcpServers", None)
            if data:
                write_json(path, data)
            else:
                path.unlink()
    codex_toml = home / ".codex" / "config.toml"
    if codex_toml.is_file():
        if spec.mcp_servers:
            from agentic.common import strip_managed_block

            strip_managed_block(codex_toml, start="# >>> AgenticContext Ext MCP >>>", end="# <<< AgenticContext Ext MCP <<<")
        if spec.opt_in_mcps:
            from agentic.tools_mgr import _TOOL_CATALOG, _toggle_codex_mcp

            for name in spec.opt_in_mcps:
                if name in _TOOL_CATALOG:
                    _toggle_codex_mcp(name, False, home, home / ".local" / "bin")
    if spec.opt_in_mcps:
        from agentic.tools_mgr import _TOOL_CATALOG, _toggle_vscode_mcp

        for name in spec.opt_in_mcps:
            if name in _TOOL_CATALOG:
                _toggle_vscode_mcp(name, False, home, home / ".local" / "bin")


def remove_extension_customizations(ext_id: str, home: Path) -> None:
    """Deletes an extension's skills, subagents, MCP entries, plugins, and launchers from home."""
    spec = EXT_BY_ID[ext_id]
    for rel in _SKILL_HOMES:
        root = home / rel
        for sk in spec.skills:
            shutil.rmtree(root / sk, ignore_errors=True)
        remove_if_empty(root)
    for rel in _AGENT_HOMES:
        root = home / rel
        for ag in spec.subagents:
            for cand in (root / ag, root / ag.replace(".md", ".agent.md")):
                if cand.is_file() or cand.is_symlink():
                    cand.unlink()
        remove_if_empty(root)
    codex_agents = home / ".codex" / "agents"
    for ag in spec.subagents:
        p = codex_agents / ag.replace(".md", ".toml")
        if p.is_file() or p.is_symlink():
            p.unlink()
    remove_if_empty(codex_agents)

    _remove_ext_mcps(spec, home)

    plugins_root = home / ".gemini" / "config" / "plugins"
    for plug in spec.agy_disabled_plugins:
        shutil.rmtree(plugins_root / plug, ignore_errors=True)
    # Also remove from staged core plugin if present.
    core_plug = plugins_root / "agentic-context"
    if core_plug.is_dir():
        for sk in spec.skills:
            shutil.rmtree(core_plug / "skills" / sk, ignore_errors=True)
        for ag in spec.subagents:
            p = core_plug / "agents" / ag
            if p.is_file() or p.is_symlink():
                p.unlink()


def _install_optional_cli(cli_id: str) -> bool:
    item = _OPTIONAL_CLI_SPECS.get(cli_id)
    if not item:
        return False
    bin_name, cmd = item
    exe = shutil.which(cmd[0])
    if shutil.which(bin_name) or not exe:
        return False
    try:
        r = subprocess.run([exe, *cmd[1:]], check=False, capture_output=True, text=True, timeout=60)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _remove_optional_cli(cli_id: str) -> None:
    item = _OPTIONAL_UNINSTALL_PKGS.get(cli_id)
    if not item:
        return
    mgr, pkg = item
    exe = shutil.which(mgr)
    if not exe:
        return
    args = {"npm": ["uninstall", "-g", pkg], "uv": ["tool", "uninstall", pkg], "brew": ["uninstall", pkg]}[mgr]
    subprocess.run([exe, *args], check=False, capture_output=True)


def install_extensions(
    ext_ids: list[str],
    home: Path,
    *,
    bin_dir: Path | None = None,
    run_network: bool = True,
    profile: str | None = None,
    repo: Path = REPO,
    emit=print,
) -> list[str]:
    """Installs one or more extensions, deploys their customizations, and records them in manifest."""
    valid = validate_extension_ids(ext_ids)
    if not valid:
        return get_installed_extensions(home)
    eff_bin = bin_dir or (home / ".local" / "bin")
    deploy_extension_customizations(valid, home, repo=repo)

    for eid in valid:
        spec = EXT_BY_ID[eid]
        _apply_ext_mcps(spec, home)
        if run_network:
            for tool in spec.pinned_tools:
                ensure_tool(tool, eff_bin)
            for cli_id in spec.optional_clis:
                _install_optional_cli(cli_id)
            if spec.has_venv and eid == "web-browser":
                ensure_web_research(home, eff_bin)
            if spec.agy_disabled_plugins:
                ensure_antigravity_disabled_plugins(home, eff_bin, run_network=True)
        if eid == "mcp-bridge":
            from agentic.tools_mgr import set_tool_state

            set_tool_state("agentic-mcp", True, home, bin_dir=eff_bin, agent="all")
        if "ai-text-detect" in spec.launchers:
            launcher(eff_bin, "ai-text-detect", sys.executable, repo / "scripts" / "ai_text_detect.py", flags=("-I",))
        if spec.sidecar:
            if run_network:
                from agentic.extensions.sidecar import install_sidecar

                install_sidecar(eid, home, repo=repo, profile=profile, emit=emit)
            else:
                emit(f"note: skipped network sidecar install for '{eid}' (--no-network).")

    merged = sorted(set(get_installed_extensions(home)) | set(valid))
    set_installed_extensions(home, merged)
    return merged


def remove_extensions(
    ext_ids: list[str],
    home: Path,
    *,
    bin_dir: Path | None = None,
    purge: bool = False,
    run_system: bool = True,
) -> list[str]:
    """Removes specified extensions cleanly while preserving user configs and memory."""
    valid = validate_extension_ids(ext_ids)
    eff_bin = bin_dir or (home / ".local" / "bin")
    for eid in valid:
        spec = EXT_BY_ID[eid]
        remove_extension_customizations(eid, home)
        for name in spec.launchers:
            for ext in ("", ".cmd"):
                p = eff_bin / f"{name}{ext}"
                if p.is_file() or p.is_symlink():
                    p.unlink()
        if spec.has_venv and eid == "web-browser":
            shutil.rmtree(home / ".local" / "share" / "agentic-context" / "web-research-venv", ignore_errors=True)
        if purge:
            if "github.db" in spec.caches:
                from agentic.github_client import close_github_cache

                close_github_cache()
            for cache_name in spec.caches:
                for suf in ("", "-wal", "-shm"):
                    p = home / ".cache" / "agentic-context" / f"{cache_name}{suf}"
                    if p.is_file():
                        p.unlink()
            if spec.sidecar:
                shutil.rmtree(home / ".local" / "share" / "agentic-context" / "extensions" / spec.sidecar, ignore_errors=True)
        if run_system and purge:
            for cli_id in spec.optional_clis:
                _remove_optional_cli(cli_id)

    remaining = sorted(set(get_installed_extensions(home)) - set(valid))
    set_installed_extensions(home, remaining)
    return remaining


def sync_installed_extensions(home: Path, bin_dir: Path | None = None, *, run_network: bool = True) -> list[str]:
    """Re-applies customizations and tools for already-installed extensions without prompting."""
    installed = get_installed_extensions(home)
    if not installed:
        return []
    return install_extensions(installed, home, bin_dir=bin_dir, run_network=run_network)
