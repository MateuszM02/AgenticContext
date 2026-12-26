"""Inspect and toggle optional AgenticContext plugins, MCP servers, and CLI tools."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from agentic.common import mcp_servers_of, read_json, write_json
from agentic.installer.ecosystem import _bin_exe, _upsert_codex_mcp_block, strip_codex_mcp_block

_TOOL_CATALOG = {
    "cbm": {"kind": "plugin", "role": "Tree-sitter code graph", "est_tokens": 450, "bin": "codebase-memory-mcp"},
    "fast-anything": {"kind": "plugin", "role": "Command profiler & bench", "est_tokens": 350, "bin": "fast-anything"},
    "egm": {"kind": "plugin", "role": "Elephant-Goldfish design review", "est_tokens": 500, "bin": None},
    "mcpls": {"kind": "mcp", "role": "LSP bridge (pyright + tsserver)", "est_tokens": 900, "bin": "mcpls"},
    "context7": {"kind": "mcp", "role": "Live library docs", "est_tokens": 300, "bin": None},
    "chrome-devtools": {"kind": "mcp", "role": "Browser/DOM/LCP debugging", "est_tokens": 700, "bin": None},
    "web-research": {"kind": "cli", "role": "Keyless search + trafilatura text", "est_tokens": 0, "bin": "web-research"},
    "skillspector": {"kind": "cli", "role": "Skill security auditor", "est_tokens": 0, "bin": "skillspector"},
    "ruff": {"kind": "cli", "role": "Fast Python linter/formatter", "est_tokens": 0, "bin": "ruff"},
    "sqlite-utils": {"kind": "cli", "role": "SQLite inspection & query CLI", "est_tokens": 0, "bin": "sqlite-utils"},
    "sg": {"kind": "cli", "role": "ast-grep structural code search", "est_tokens": 0, "bin": "sg"},
    "mcp2cli": {"kind": "cli", "role": "On-demand MCP/OpenAPI CLI bridge", "est_tokens": 0, "bin": "mcp2cli"},
    "actionlint": {"kind": "cli", "role": "GitHub Actions workflow linter", "est_tokens": 0, "bin": "actionlint"},
    "hurl": {"kind": "cli", "role": "Plain-text HTTP test runner", "est_tokens": 0, "bin": "hurl"},
    "agent-browser": {"kind": "cli", "role": "Token-light headless browser CLI", "est_tokens": 0, "bin": "agent-browser"},
}

_MCP_FILES = {
    "agy": Path(".gemini") / "config" / "mcp_config.json",
    "claude": Path(".claude.json"),
    "copilot": Path(".copilot") / "mcp-config.json",
    "cursor": Path(".cursor") / "mcp.json",
}
_ALL_MCP_AGENTS = ("agy", "claude", "copilot", "cursor", "codex")


def _is_real_home(home: Path) -> bool:
    try:
        if os.name == "posix":
            import pwd

            real = pwd.getpwuid(os.getuid()).pw_dir
            return os.path.normcase(os.path.realpath(str(home))) == os.path.normcase(os.path.realpath(real))
        return not str(home).lower().startswith(os.path.realpath(os.environ.get("TEMP") or "").lower() or "\0")
    except Exception:
        return False


def _safe_is_file(p: Path) -> bool:
    try:
        return p.is_file()
    except OSError:
        return False


def _safe_is_dir(p: Path) -> bool:
    try:
        return p.is_dir()
    except OSError:
        return False


def _bin_present(name: str | None, bin_dir: Path, real_home: bool) -> bool:
    if not name:
        return False
    if any(_safe_is_file(bin_dir / f"{name}{ext}") for ext in ("", ".exe", ".cmd")):
        return True
    return bool(real_home and shutil.which(name))


def _mcp_spec(name: str, home: Path, bin_dir: Path) -> dict:
    if name == "mcpls":
        mcpls_cfg = (home / ".config" / "mcpls" / "mcpls.toml").as_posix()
        path_env = (
            f"{bin_dir.as_posix()}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
            if os.name != "nt"
            else os.environ.get("PATH", "")
        )
        return {
            "command": _bin_exe(bin_dir, "mcpls"),
            "args": ["--config", mcpls_cfg],
            "env": {"PATH": path_env},
        }
    if name == "context7":
        return {"command": "npx", "args": ["-y", "@upstash/context7-mcp"]}
    return {"command": "npx", "args": ["-y", "chrome-devtools-mcp@latest"]}


def _codex_block_servers(codex_toml: Path) -> set[str]:
    if not _safe_is_file(codex_toml):
        return set()
    try:
        text = codex_toml.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return set(re.findall(r"(?m)^\s*\[mcp_servers\.([A-Za-z0-9_-]+)\]\s*$", text))


def _read_codex_managed_block(codex_toml: Path, home: Path, bin_dir: Path) -> dict[str, dict]:
    found: dict[str, dict] = {}
    if not codex_toml.is_file():
        return found
    raw = codex_toml.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    m = re.search(r"# >>> AgenticContext MCP >>>\n(.*?)\n# <<< AgenticContext MCP <<<", raw, re.S)
    if not m:
        return found
    for sname in re.findall(r"(?m)^\s*\[mcp_servers\.([A-Za-z0-9_-]+)\]\s*$", m.group(1)):
        if sname in ("mcpls", "context7", "chrome-devtools"):
            found[sname] = _mcp_spec(sname, home, bin_dir)
    return found


def list_tools(home: Path, bin_dir: Path | None = None) -> list[dict]:
    """Returns installed and enabled state for managed plugins, MCP servers, and optional CLIs."""
    eff_bin = bin_dir or (home / ".local" / "bin")
    real_home = _is_real_home(home)
    plugins_root = home / ".gemini" / "config" / "plugins"
    codex_servers = _codex_block_servers(home / ".codex" / "config.toml")

    out: list[dict] = []
    for name, info in _TOOL_CATALOG.items():
        kind = info["kind"]
        enabled_in: list[str] = []
        installed = _bin_present(info["bin"], eff_bin, real_home)

        if kind == "plugin":
            pj = plugins_root / name / "plugin.json"
            if _safe_is_file(pj):
                installed = True
                try:
                    meta = read_json(pj)
                    if meta.get("disabled") is not True:
                        enabled_in.append("agy")
                except (OSError, ValueError, SystemExit):
                    pass
        elif kind == "mcp":
            for ag, rel in _MCP_FILES.items():
                p = home / rel
                if _safe_is_file(p):
                    try:
                        if name in mcp_servers_of(read_json(p), p):
                            enabled_in.append(ag)
                            installed = True
                    except (OSError, ValueError, SystemExit):
                        pass
            if name in codex_servers:
                enabled_in.append("codex")
                installed = True
            if name == "context7" and _safe_is_dir(plugins_root / "context7"):
                enabled_in.append("agy-plugin")
                installed = True
            if name == "chrome-devtools" and _safe_is_dir(plugins_root / "chrome-devtools-plugin"):
                enabled_in.append("agy-plugin")
                installed = True
        else:
            if installed:
                enabled_in.append("cli")

        out.append({
            "name": name,
            "kind": kind,
            "role": info["role"],
            "installed": installed,
            "enabled_in": enabled_in,
            "est_tokens": info["est_tokens"],
        })
    return out


def set_tool_state(
    name: str,
    enabled: bool,
    home: Path,
    bin_dir: Path | None = None,
    agent: str = "all",
) -> dict:
    """Enables or disables a managed Antigravity plugin or MCP server."""
    if name not in _TOOL_CATALOG:
        raise ValueError(f"unknown tool {name!r}; expected one of: {', '.join(sorted(_TOOL_CATALOG))}")
    info = _TOOL_CATALOG[name]
    eff_bin = bin_dir or (home / ".local" / "bin")
    real_home = _is_real_home(home)
    changed: list[str] = []

    if info["kind"] == "cli":
        raise ValueError(f"{name!r} is a 0-token CLI tool; nothing to toggle")

    if info["kind"] == "plugin":
        pj = home / ".gemini" / "config" / "plugins" / name / "plugin.json"
        if not pj.is_file():
            raise ValueError(f"plugin {name!r} is not installed at {pj}")
        meta = read_json(pj)
        meta["disabled"] = not enabled
        write_json(pj, meta)
        changed.append(f"agy plugin.json ({'enabled' if enabled else 'disabled'})")
        if real_home and shutil.which("agy"):
            action = "enable" if enabled else "disable"
            subprocess.run(["agy", "plugin", action, name], check=False, capture_output=True)
            changed.append(f"agy plugin {action} {name}")
        return {"name": name, "enabled": enabled, "changed": changed}

    # MCP server toggle
    targets = list(_ALL_MCP_AGENTS) if agent == "all" else [agent]
    for ag in targets:
        if ag == "codex":
            codex_toml = home / ".codex" / "config.toml"
            if not (codex_toml.is_file() or (enabled and (home / ".codex").is_dir())):
                continue
            servers = _read_codex_managed_block(codex_toml, home, eff_bin)
            if enabled:
                servers[name] = _mcp_spec(name, home, eff_bin)
                _upsert_codex_mcp_block(codex_toml, servers)
                changed.append("codex")
            elif name in servers:
                del servers[name]
                if servers:
                    _upsert_codex_mcp_block(codex_toml, servers)
                else:
                    strip_codex_mcp_block(codex_toml)
                changed.append("codex")
            continue

        rel = _MCP_FILES.get(ag)
        if not rel:
            continue
        p = home / rel
        if not p.is_file() and not (enabled and p.parent.is_dir()):
            continue
        data = read_json(p)
        servers = dict(mcp_servers_of(data, p))
        if enabled:
            servers[name] = _mcp_spec(name, home, eff_bin)
            data["mcpServers"] = servers
            write_json(p, data)
            changed.append(ag)
        elif name in servers:
            del servers[name]
            data["mcpServers"] = servers
            write_json(p, data)
            changed.append(ag)

    return {"name": name, "enabled": enabled, "changed": changed}


def format_tools(items: list[dict]) -> str:
    """Formats tool catalog entries as a compact plain-text table."""
    lines = [f"{'Tool':<16} {'Kind':<7} {'Inst':<4} {'Tok~':>5}  {'Enabled In':<28} Role"]
    for it in items:
        inst = "yes" if it["installed"] else "no"
        en = ",".join(it["enabled_in"]) if it["enabled_in"] else "off"
        lines.append(f"{it['name']:<16} {it['kind']:<7} {inst:<4} {it['est_tokens']:>5}  {en:<28} {it['role']}")
    return "\n".join(lines)
