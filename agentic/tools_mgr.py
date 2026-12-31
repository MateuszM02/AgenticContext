"""Inspect and toggle optional AgenticContext plugins, MCP servers, and CLI tools."""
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
    is_real_user_home as _is_real_home,
    mcp_servers_of,
    read_json,
    safe_is_file as _safe_is_file,
    write_json,
)
from agentic.installer.ecosystem import _bin_exe, _upsert_codex_mcp_block, strip_codex_mcp_block

_TOOL_CATALOG = {
    "cbm": {"kind": "plugin", "role": "Tree-sitter code graph", "est_tokens": 450, "bin": "codebase-memory-mcp"},
    "fast-anything": {"kind": "plugin", "role": "Command profiler & bench", "est_tokens": 350, "bin": "fast-anything"},
    "egm": {"kind": "plugin", "role": "Elephant-Goldfish design review", "est_tokens": 500, "bin": None},
    "mcpls": {"kind": "mcp", "role": "LSP bridge (pyright + tsserver)", "est_tokens": 900, "bin": "mcpls"},
    "context7": {"kind": "mcp", "role": "Live library docs", "est_tokens": 300, "bin": None},
    "chrome-devtools": {"kind": "mcp", "role": "Browser/DOM/LCP debugging", "est_tokens": 700, "bin": None},
    "agentic-mcp": {"kind": "mcp", "role": "Unified AgenticContext stdio MCP", "est_tokens": 600, "bin": None},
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
_ALL_MCP_AGENTS = ("agy", "claude", "copilot", "cursor", "codex", "vscode")
_MANAGED_MCP_NAMES = tuple(name for name, info in _TOOL_CATALOG.items() if info["kind"] == "mcp")


def _vscode_mcp_files(home: Path) -> list[Path]:
    """Returns user mcp.json paths for installed VS Code and VS Code Insiders editions."""
    real_home = _is_real_home(home)
    if os.name == "nt":
        base = Path(os.environ["APPDATA"]) if (real_home and os.environ.get("APPDATA")) else (home / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ["XDG_CONFIG_HOME"]) if (real_home and os.environ.get("XDG_CONFIG_HOME")) else (home / ".config")
    out: list[Path] = []
    for app in ("Code", "Code - Insiders"):
        if _safe_is_dir(base / app):
            out.append(base / app / "User" / "mcp.json")
    return out


def _strip_jsonc(text: str) -> str:
    """Strips // comments, /* */ comments, and trailing commas outside JSON strings."""
    out: list[str] = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    no_comments = "".join(out)
    cleaned: list[str] = []
    i, n = 0, len(no_comments)
    in_str = False
    while i < n:
        ch = no_comments[i]
        if in_str:
            cleaned.append(ch)
            if ch == "\\" and i + 1 < n:
                cleaned.append(no_comments[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            cleaned.append(ch)
        elif ch == ",":
            j = i + 1
            while j < n and no_comments[j].isspace():
                j += 1
            if j >= n or no_comments[j] not in ("}", "]"):
                cleaned.append(ch)
        else:
            cleaned.append(ch)
        i += 1
    return "".join(cleaned).strip()


def _parse_jsonc(text: str) -> dict:
    """Parses VS Code JSONC text into a JSON object dict."""
    cleaned = _strip_jsonc(text)
    if not cleaned:
        return {}
    doc = json.loads(cleaned)
    if not isinstance(doc, dict):
        raise ValueError("mcp.json must contain a JSON object")
    return doc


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
    if name == "agentic-mcp":
        return {
            "command": sys.executable,
            "args": ["-I", str(REPO / "scripts" / "agentic_cli.py"), "mcp", "serve"],
        }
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
        if sname in _MANAGED_MCP_NAMES:
            found[sname] = _mcp_spec(sname, home, bin_dir)
    return found


def _vscode_has_server(home: Path, name: str) -> bool:
    for p in _vscode_mcp_files(home):
        if _safe_is_file(p):
            try:
                doc = _parse_jsonc(p.read_text(encoding="utf-8", errors="replace"))
                servers = doc.get("servers")
                if isinstance(servers, dict) and name in servers:
                    return True
            except (OSError, ValueError):
                pass
    return False


def _drop_if_empty_vscode(path: Path) -> None:
    try:
        doc = _parse_jsonc(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return
    if all(k in ("servers", "inputs") and not doc[k] for k in doc):
        try:
            path.unlink()
            backup = path.with_name(f"{path.name}.agentic-backup")
            if backup.is_file():
                backup.unlink()
        except OSError:
            pass


def _toggle_vscode_mcp(name: str, enabled: bool, home: Path, eff_bin: Path) -> bool:
    files = _vscode_mcp_files(home)
    if not files:
        return False
    changed = False
    spec = _mcp_spec(name, home, eff_bin)
    entry = {"type": "http", "url": spec["url"]} if "url" in spec else {"type": "stdio", **spec}
    for path in files:
        exists = _safe_is_file(path)
        if not exists and not enabled:
            continue
        doc = _parse_jsonc(path.read_text(encoding="utf-8", errors="replace")) if exists else {}
        servers = doc.get("servers") if isinstance(doc.get("servers"), dict) else {}
        if enabled:
            if servers.get(name) == entry:
                continue
            servers[name] = entry
            doc["servers"] = servers
            doc.setdefault("inputs", [])
        else:
            if name not in servers:
                continue
            del servers[name]
            doc["servers"] = servers
        backup = path.with_name(f"{path.name}.agentic-backup")
        if exists and not backup.exists():
            shutil.copy2(path, backup)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, doc)
        if not enabled:
            _drop_if_empty_vscode(path)
        changed = True
    return changed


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
            if _vscode_has_server(home, name):
                enabled_in.append("vscode")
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


def _toggle_plugin(name: str, enabled: bool, home: Path, real_home: bool) -> list[str]:
    pj = home / ".gemini" / "config" / "plugins" / name / "plugin.json"
    if not pj.is_file():
        raise ValueError(f"plugin {name!r} is not installed at {pj}")
    meta = read_json(pj)
    meta["disabled"] = not enabled
    write_json(pj, meta)
    changed = [f"agy plugin.json ({'enabled' if enabled else 'disabled'})"]
    agy_exe = shutil.which("agy") if real_home else None
    if agy_exe:
        action = "enable" if enabled else "disable"
        subprocess.run([agy_exe, "plugin", action, name], check=False, capture_output=True)
        changed.append(f"agy plugin {action} {name}")
    return changed


def _toggle_codex_mcp(name: str, enabled: bool, home: Path, eff_bin: Path) -> bool:
    codex_toml = home / ".codex" / "config.toml"
    if not (codex_toml.is_file() or (enabled and (home / ".codex").is_dir())):
        return False
    servers = _read_codex_managed_block(codex_toml, home, eff_bin)
    if enabled:
        servers[name] = _mcp_spec(name, home, eff_bin)
        _upsert_codex_mcp_block(codex_toml, servers)
        return True
    if name not in servers:
        return False
    del servers[name]
    if servers:
        _upsert_codex_mcp_block(codex_toml, servers)
    else:
        strip_codex_mcp_block(codex_toml, managed_names=(name,))
    return True


def _toggle_json_mcp(ag: str, name: str, enabled: bool, home: Path, eff_bin: Path) -> bool:
    rel = _MCP_FILES.get(ag)
    if not rel:
        return False
    p = home / rel
    if not p.is_file() and not (enabled and p.parent.is_dir()):
        return False
    data = read_json(p)
    servers = dict(mcp_servers_of(data, p))
    if enabled:
        servers[name] = _mcp_spec(name, home, eff_bin)
    elif name in servers:
        del servers[name]
    else:
        return False
    data["mcpServers"] = servers
    write_json(p, data)
    return True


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
    if agent != "all" and agent not in _ALL_MCP_AGENTS:
        raise ValueError(f"unknown agent {agent!r}; expected 'all' or one of: {', '.join(_ALL_MCP_AGENTS)}")
    info = _TOOL_CATALOG[name]
    if info["kind"] == "cli":
        raise ValueError(f"{name!r} is a 0-token CLI tool; nothing to toggle")
    eff_bin = bin_dir or (home / ".local" / "bin")
    if info["kind"] == "plugin":
        return {"name": name, "enabled": enabled, "changed": _toggle_plugin(name, enabled, home, _is_real_home(home))}
    targets = list(_ALL_MCP_AGENTS) if agent == "all" else [agent]
    changed: list[str] = []
    for ag in targets:
        if ag == "codex":
            ok = _toggle_codex_mcp(name, enabled, home, eff_bin)
        elif ag == "vscode":
            ok = _toggle_vscode_mcp(name, enabled, home, eff_bin)
        else:
            ok = _toggle_json_mcp(ag, name, enabled, home, eff_bin)
        if ok:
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
