"""Shell profile, environment variables, install manifest, and ~/.local/bin launcher helpers."""
from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from agentic import REPO
from agentic.common import MANIFEST_REL, SERVERS, read_json, run_cmd, upsert_managed_block, write_json, write_lf
from agentic.installer.deps import bin_path


def _sh_double_quote_escape(value: str) -> str:
    if any(ch in value for ch in ("\n", "\r", "\x00")):
        raise ValueError(f"shell env value contains forbidden control character: {value!r}")
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")


def update_shell_profile(home: Path, env_vars: dict[str, str]) -> Path:
    """Writes or updates a managed AgenticContext env + PATH + completion block in ~/.zshrc or ~/.bashrc."""
    profile = home / (".zshrc" if (sys.platform == "darwin" or "zsh" in os.environ.get("SHELL", "")) else ".bashrc")
    lines = [
        *(f'export {k}="{_sh_double_quote_escape(v)}"' for k, v in env_vars.items()),
        'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac',
        '[ -d "$HOME/.local/share/agentic-context/node/bin" ] && case ":$PATH:" in *":$HOME/.local/share/agentic-context/node/bin:"*) ;; *) export PATH="$HOME/.local/share/agentic-context/node/bin:$PATH" ;; esac',
    ]
    if profile.name == ".zshrc":
        lines.extend([
            'if [ -d "$HOME/.local/share/agentic-context/completions" ]; then',
            '  fpath=("$HOME/.local/share/agentic-context/completions" $fpath)',
            '  if (( $+functions[compdef] )); then',
            '    autoload -Uz _agentic-context && compdef _agentic-context agentic-context agent-memory agentic-doctor security-scan ai-text-detect web-research',
            '  else',
            '    autoload -Uz compinit && compinit -i',
            '  fi',
            'fi',
        ])
    else:
        lines.append(
            '[ -f "$HOME/.local/share/agentic-context/completions/agentic-context.bash" ] && . "$HOME/.local/share/agentic-context/completions/agentic-context.bash"'
        )
    return upsert_managed_block(profile, "\n".join(lines))


def _ps_quote(value: str) -> str:
    return value.replace("'", "''")


def set_user_env(name: str, value: str) -> None:
    """Sets process env var and persists it in Windows User environment variables when on Windows."""
    os.environ[name] = value
    if os.name == "nt":
        run_cmd(
            "powershell",
            "-NoProfile",
            "-Command",
            f"[Environment]::SetEnvironmentVariable('{_ps_quote(name)}', '{_ps_quote(value)}', 'User')",
        )


def user_bin() -> Path:
    """Ensures ~/.local/bin exists and is added to PATH."""
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        q_bin = _ps_quote(str(bin_dir))
        run_cmd(
            "powershell",
            "-NoProfile",
            "-Command",
            f"$p=[Environment]::GetEnvironmentVariable('Path','User'); if (-not $p) {{ $p='' }}; "
            f"if (($p -split ';') -notcontains '{q_bin}') "
            f"{{ $n = if ($p) {{ $p.TrimEnd(';') + ';{q_bin}' }} else {{ '{q_bin}' }}; "
            f"[Environment]::SetEnvironmentVariable('Path', $n, 'User') }}",
        )
    if str(bin_dir) not in os.environ["PATH"].split(os.pathsep):
        os.environ["PATH"] += os.pathsep + str(bin_dir)
    return bin_dir


def record_manifest(home: Path, updates: dict) -> Path:
    """Merges install tracking metadata into home/.local/state/agentic-context/install-manifest.json."""
    path = home / MANIFEST_REL
    data: dict = {}
    if path.is_file():
        try:
            loaded = read_json(path)
            if isinstance(loaded, dict):
                data = loaded
        except (SystemExit, OSError, ValueError):
            print(f"warning: resetting corrupt install manifest at {path}", file=sys.stderr)
            data = {}
    for k, v in updates.items():
        if isinstance(v, list):
            existing = data.get(k)
            cur = list(existing) if isinstance(existing, list) else []
            for item in v:
                if item not in cur:
                    cur.append(item)
            data[k] = cur
        elif isinstance(v, dict) and isinstance(data.get(k), dict):
            data[k] = {**data[k], **v}
        else:
            data[k] = v
    write_json(path, data)
    return path


def launcher(bin_dir: Path, command: str, program, script, flags: tuple[str, ...] = ()) -> None:
    """Writes ~/.local/bin/<command> that runs `program [flags...] script args...`."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        args = " ".join([f'"{program}"', *flags, f'"{script}"'])
        (bin_dir / f"{command}.cmd").write_bytes(f"@{args} %*\r\n".encode("utf-8"))
    else:
        args = " ".join([shlex.quote(str(program)), *flags, shlex.quote(str(script))])
        target = bin_dir / command
        write_lf(target, f"#!/bin/sh\nexec {args} \"$@\"\n")
        target.chmod(0o755)


def link_commands(bin_dir: Path) -> None:
    """Writes Core launchers for language servers, agentic-context, security-scan, agent-memory, and agentic-doctor."""
    for command, package in SERVERS.items():
        launcher(bin_dir, command, "node", bin_path(package, command))
    launcher(bin_dir, "agentic-context", sys.executable, REPO / "scripts" / "agentic_cli.py", flags=("-I",))
    launcher(bin_dir, "security-scan", sys.executable, REPO / "scripts" / "scan.py", flags=("-I",))
    launcher(bin_dir, "agent-memory", sys.executable, REPO / "scripts" / "memory_store.py", flags=("-I",))
    launcher(bin_dir, "agentic-doctor", sys.executable, REPO / "scripts" / "doctor.py", flags=("-I",))
