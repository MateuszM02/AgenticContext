"""Cross-agent ecosystem packaging: mcpls config, web-research venv, optional CLIs, disabled AGY plugins, and MCP sync."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import venv
from pathlib import Path

from agentic import REPO
from agentic.common import (
    MANAGED_MCP_NAMES,
    mcp_servers_of,
    read_json,
    remove_if_empty,
    strip_managed_block,
    upsert_managed_block,
    write_json,
    write_lf,
)

_CODEX_MCP_START = "# >>> AgenticContext MCP >>>"
_CODEX_MCP_END = "# <<< AgenticContext MCP <<<"
_EGM_REPO = "https://github.com/google/elephant-goldfish-model.git"
_EGM_TAG = "v0.2.0"
_MARKETPLACE_PLUGINS = (
    ("context7", "Context7"),
    ("chrome-devtools-plugin", "Chrome DevTools"),
    ("github", "GitHub"),
)


def _toml_str(val: str) -> str:
    return json.dumps(val, ensure_ascii=False)


def _bin_exe(bin_dir: Path, name: str) -> str:
    if os.name == "nt":
        for ext in (".exe", ".cmd", ""):
            cand = bin_dir / f"{name}{ext}"
            if cand.exists():
                return cand.as_posix()
        return (bin_dir / f"{name}.exe").as_posix()
    return (bin_dir / name).as_posix()


def ensure_mcpls_config(home: Path, bin_dir: Path) -> Path:
    """Writes ~/.config/mcpls/mcpls.toml using local pyright/tsserver launchers unless user-managed."""
    cfg_path = home / ".config" / "mcpls" / "mcpls.toml"
    if cfg_path.is_file():
        try:
            if re.search(r"(?m)^#\s*user-managed\s*$", cfg_path.read_text(encoding="utf-8", errors="replace")):
                return cfg_path
        except OSError:
            pass
    pyright = _bin_exe(bin_dir, "pyright-langserver")
    tsls = _bin_exe(bin_dir, "typescript-language-server")
    content = (
        "# Managed by AgenticContext (add '# user-managed' to stop overwriting)\n"
        "[workspace]\n"
        'position_encodings = ["utf-8", "utf-16"]\n\n'
        "[[lsp_servers]]\n"
        'language_id = "python"\n'
        f"command = {_toml_str(pyright)}\n"
        'args = ["--stdio"]\n'
        'file_patterns = ["**/*.py", "**/*.pyi"]\n'
        "timeout_seconds = 30\n\n"
        "[lsp_servers.heuristics]\n"
        'project_markers = ["pyproject.toml", "uv.lock", "requirements.txt", "setup.py"]\n\n'
        "[[lsp_servers]]\n"
        'language_id = "typescript"\n'
        f"command = {_toml_str(tsls)}\n"
        'args = ["--stdio"]\n'
        'file_patterns = ["**/*.ts", "**/*.tsx", "**/*.js", "**/*.jsx", "**/*.mjs", "**/*.cjs"]\n'
        "timeout_seconds = 30\n\n"
        "[lsp_servers.heuristics]\n"
        'project_markers = ["tsconfig.json", "jsconfig.json", "package.json"]\n'
    )
    write_lf(cfg_path, content)
    return cfg_path


def _venv_python(venv_dir: Path) -> Path:
    return venv_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_web_research(home: Path, bin_dir: Path) -> str | None:
    """Installs trafilatura + ddgs in a managed venv and writes the web-research launcher."""
    venv_dir = home / ".local" / "share" / "agentic-context" / "web-research-venv"
    vpy = _venv_python(venv_dir)
    ready = False
    if vpy.is_file():
        chk = subprocess.run(
            [str(vpy), "-c", "import trafilatura; import ddgs"],
            capture_output=True,
            check=False,
        )
        ready = chk.returncode == 0
    if not ready:
        venv_dir.parent.mkdir(parents=True, exist_ok=True)
        uv_bin = shutil.which("uv")
        try:
            if uv_bin:
                if not vpy.is_file():
                    subprocess.run([uv_bin, "venv", str(venv_dir)], check=True, capture_output=True)
                subprocess.run(
                    [uv_bin, "pip", "install", "--python", str(vpy), "trafilatura", "ddgs"],
                    check=True,
                    capture_output=True,
                )
            else:
                if not vpy.is_file():
                    venv.create(venv_dir, with_pip=True)
                subprocess.run(
                    [str(vpy), "-m", "pip", "install", "-q", "trafilatura", "ddgs"],
                    check=True,
                    capture_output=True,
                )
        except Exception as e:
            print(f"note: could not install web-research dependencies ({e}); run install.py online to retry")
            return None
        print(f"installed web-research venv: {venv_dir}")

    script = (REPO / "scripts" / "web_research.py").as_posix()
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        target = bin_dir / "web-research.cmd"
        target.write_bytes(f'@echo off\r\n"{vpy}" -I "{script}" %*\r\n'.encode("utf-8"))
        return target.name
    target = bin_dir / "web-research"
    write_lf(target, f'#!/bin/sh\nexec "{vpy.as_posix()}" -I "{script}" "$@"\n')
    target.chmod(0o755)
    return target.name


def ensure_optional_clis() -> list[str]:
    """Installs permissive optional CLIs if missing (graceful and offline-safe, 60s timeout each)."""
    installed: list[str] = []

    def _try_install(label: str, bin_name: str, cmd: list[str]) -> None:
        exe = shutil.which(cmd[0])
        if shutil.which(bin_name) or not exe:
            return
        try:
            r = subprocess.run([exe, *cmd[1:]], check=False, capture_output=True, text=True, timeout=60)
            if r.returncode == 0:
                installed.append(label)
                print(f"installed optional CLI: {label}")
            else:
                print(f"note: could not install {label} (offline or permissions)")
        except (OSError, subprocess.TimeoutExpired):
            print(f"note: timed out or failed installing {label}")

    _try_install("fast-anything", "fast-anything", ["npm", "install", "-g", "@el4cteo/fast-anything"])
    _try_install("agent-browser", "agent-browser", ["npm", "install", "-g", "agent-browser"])
    _try_install("skillspector", "skillspector", ["uv", "tool", "install", "git+https://github.com/NVIDIA/skillspector.git"])
    for pkg, bin_name in (
        ("ruff", "ruff"),
        ("sqlite-utils", "sqlite-utils"),
        ("ast-grep-cli", "sg"),
        ("mcp2cli", "mcp2cli"),
    ):
        _try_install(pkg, bin_name, ["uv", "tool", "install", pkg])
    if shutil.which("brew"):
        for pkg, bin_name in (("ripgrep", "rg"), ("jq", "jq"), ("actionlint", "actionlint"), ("hurl", "hurl")):
            _try_install(pkg, bin_name, ["brew", "install", pkg])
    return installed


def _fast_anything_mcp_spec() -> dict | None:
    node = shutil.which("node")
    if not node:
        return None
    cli_js: Path | None = None
    npm = shutil.which("npm")
    if npm:
        r = subprocess.run([npm, "root", "-g"], capture_output=True, text=True, check=False)
        if r.returncode == 0 and r.stdout.strip():
            cand = Path(r.stdout.strip()) / "@el4cteo" / "fast-anything" / "dist" / "cli.js"
            if cand.is_file():
                cli_js = cand
    if not cli_js:
        return None
    # Use stable symlink path (e.g. /opt/homebrew/bin/node) rather than versioned Cellar path
    return {"command": node, "args": [cli_js.as_posix(), "mcp", "--cwd", "/"]}


def ensure_antigravity_disabled_plugins(home: Path, bin_dir: Path, run_network: bool = True) -> list[str]:
    """Stages cbm, fast-anything, and egm plugins OFF by default without overriding existing user toggles."""
    plugins_root = home / ".gemini" / "config" / "plugins"
    plugins_root.mkdir(parents=True, exist_ok=True)
    created: list[str] = []

    cbm_dir = plugins_root / "cbm"
    if not (cbm_dir / "plugin.json").is_file():
        write_json(cbm_dir / "plugin.json", {
            "name": "cbm",
            "displayName": "Codebase Memory MCP",
            "description": "Local Tree-sitter knowledge graph for multi-file call tracing and change impact analysis. Disabled by default to save tokens; also usable via CLI.",
            "version": "0.13.0",
            "repository": "https://github.com/DeusData/codebase-memory-mcp",
            "disabled": True,
        })
        write_json(cbm_dir / "mcp_config.json", {
            "mcpServers": {"cbm": {"command": _bin_exe(bin_dir, "codebase-memory-mcp")}}
        })
        created.append("cbm")

    fa_dir = plugins_root / "fast-anything"
    fa_spec = _fast_anything_mcp_spec()
    if fa_spec and not (fa_dir / "plugin.json").is_file():
        write_json(fa_dir / "plugin.json", {
            "name": "fast-anything",
            "displayName": "Fast Anything",
            "description": "Profile slow commands, test speedups in an isolated copy, and prove time/memory gains. Disabled by default to save tokens; CLI always available.",
            "version": "4.0.1",
            "repository": "https://github.com/EL4CTEO/fast-anything",
            "disabled": True,
        })
        write_json(fa_dir / "mcp_config.json", {"mcpServers": {"fast-anything": fa_spec}})
        created.append("fast-anything")

    egm_dir = plugins_root / "egm"
    if run_network and not (egm_dir / "plugin.json").is_file() and shutil.which("git"):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "egm-src"
            r = subprocess.run(
                ["git", "clone", "--depth", "1", "--branch", _EGM_TAG, _EGM_REPO, str(src)],
                capture_output=True,
                text=True,
                check=False,
            )
            if r.returncode == 0:
                egm_dir.mkdir(parents=True, exist_ok=True)
                for item in ("skills", "agents", "assets", "resources", "scripts", "README.md"):
                    sp = src / item
                    if sp.is_dir():
                        shutil.copytree(sp, egm_dir / item, dirs_exist_ok=True)
                    elif sp.is_file():
                        shutil.copy2(sp, egm_dir / item)
                write_json(egm_dir / "plugin.json", {
                    "name": "egm",
                    "displayName": "Elephant-Goldfish Model",
                    "version": _EGM_TAG.lstrip("v"),
                    "description": "Develop ideas with context and review documents with fresh eyes. Disabled by default to save tokens.",
                    "author": {"name": "Google"},
                    "homepage": "https://egm.dev",
                    "repository": "https://github.com/google/elephant-goldfish-model",
                    "logo": "assets/icon.svg",
                    "suggestedPrompts": [
                        "Help me turn this idea into a clear plan.",
                        "Review this proposal for gaps and unclear assumptions.",
                        "Review this software design before we build it.",
                    ],
                    "disabled": True,
                })
                created.append("egm")
            else:
                print("note: could not clone elephant-goldfish-model (offline); skipped egm plugin")

    agy = shutil.which("agy")
    if agy and run_network:
        for name in created:
            subprocess.run([agy, "plugin", "disable", name], check=False, capture_output=True)

    missing_mp = [label for dir_name, label in _MARKETPLACE_PLUGINS if not (plugins_root / dir_name).is_dir()]
    if missing_mp and run_network:
        print("tip: install Antigravity Marketplace plugins from the UI cards: " + ", ".join(missing_mp))
    return created


def _upsert_codex_mcp_block(codex_toml: Path, servers: dict[str, dict]) -> None:
    codex_toml.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for name, spec in servers.items():
        lines.append(f"[mcp_servers.{name}]")
        lines.append(f"command = {_toml_str(spec['command'])}")
        args_str = ", ".join(_toml_str(a) for a in spec.get("args", []))
        lines.append(f"args = [{args_str}]")
        env = spec.get("env")
        if isinstance(env, dict) and env:
            lines.append(f"[mcp_servers.{name}.env]")
            for ek, ev in env.items():
                lines.append(f"{ek} = {_toml_str(str(ev))}")
        lines.append("")
    upsert_managed_block(codex_toml, "\n".join(lines), start=_CODEX_MCP_START, end=_CODEX_MCP_END)


def strip_codex_mcp_block(codex_toml: Path, managed_names: tuple[str, ...] | list[str] = MANAGED_MCP_NAMES) -> bool:
    """Removes the managed Codex MCP block and any top-level managed [mcp_servers.<name>] sections."""
    changed = strip_managed_block(codex_toml, start=_CODEX_MCP_START, end=_CODEX_MCP_END)
    if not codex_toml.is_file():
        return changed
    managed = set(managed_names)
    text = codex_toml.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    kept: list[str] = []
    skip_section = False
    removed_any = False
    for line in text.splitlines():
        m_mcp = re.match(
            r'^\s*\[mcp_servers\.(?:"([A-Za-z0-9_-]+)"|([A-Za-z0-9_-]+))(?:\.[^]]+)?\]\s*(?:#.*)?$',
            line,
        )
        if m_mcp:
            skip_section = (m_mcp.group(1) or m_mcp.group(2)) in managed
            if skip_section:
                removed_any = True
                continue
            kept.append(line)
            continue
        if re.match(r"^\s*\[\[?[^]]+\]\]?\s*(?:#.*)?$", line):
            skip_section = False
        if not skip_section:
            kept.append(line)
    if removed_any:
        new_text = "\n".join(kept).strip()
        if new_text:
            write_lf(codex_toml, new_text + "\n")
        else:
            codex_toml.unlink(missing_ok=True)
            remove_if_empty(codex_toml.parent)
        return True
    if not text.strip():
        codex_toml.unlink(missing_ok=True)
        remove_if_empty(codex_toml.parent)
    return changed


def sync_cross_agent_mcps(home: Path, bin_dir: Path) -> None:
    """Configures default-on mcpls and context7 across agents; chrome-devtools is opt-in via tools enable."""
    mcpls_cfg = (home / ".config" / "mcpls" / "mcpls.toml").as_posix()
    rootless_node_bin = home / ".local" / "share" / "agentic-context" / "node" / "bin"
    extra_node = f":{rootless_node_bin.as_posix()}" if os.name != "nt" and rootless_node_bin.is_dir() else ""
    path_env = (
        f"{bin_dir.as_posix()}{extra_node}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        if os.name != "nt"
        else os.environ.get("PATH", "")
    )
    mcpls_spec = {
        "command": _bin_exe(bin_dir, "mcpls"),
        "args": ["--config", mcpls_cfg],
        "env": {"PATH": path_env},
    }
    npx_cmd = str(rootless_node_bin / "npx") if (os.name != "nt" and (rootless_node_bin / "npx").is_file()) else "npx"
    context7_spec = {"command": npx_cmd, "args": ["-y", "@upstash/context7-mcp"]}

    def _merge_json_mcp(path: Path, additions: dict[str, dict]) -> None:
        if not path.parent.is_dir() and not path.exists():
            return
        data = read_json(path)
        servers = dict(mcp_servers_of(data, path))
        for k, v in additions.items():
            servers[k] = v
        data["mcpServers"] = servers
        write_json(path, data)

    # Antigravity: mcpls only (context7/chrome-devtools come from Marketplace plugins)
    _merge_json_mcp(home / ".gemini" / "config" / "mcp_config.json", {"mcpls": mcpls_spec})
    # Claude Code: context7 only (LSP handled by pyright-lsp / typescript-lsp plugins; chrome-devtools is opt-in)
    _merge_json_mcp(home / ".claude.json", {"context7": context7_spec})
    # Copilot & Cursor: mcpls + context7 (chrome-devtools is opt-in via `agentic-context tools enable chrome-devtools`)
    default_mcps = {"mcpls": mcpls_spec, "context7": context7_spec}
    _merge_json_mcp(home / ".copilot" / "mcp-config.json", default_mcps)
    _merge_json_mcp(home / ".cursor" / "mcp.json", default_mcps)
    # Codex: managed TOML block
    if (home / ".codex").is_dir():
        _upsert_codex_mcp_block(home / ".codex" / "config.toml", default_mcps)
