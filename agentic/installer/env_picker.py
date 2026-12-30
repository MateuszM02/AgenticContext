"""Interactive cross-OS environment variable discovery, native file-explorer picking, and persistence."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from agentic import REPO
from agentic.common import (
    BLOCK_END,
    BLOCK_START,
    ENV_KEYS,
    MANIFEST_REL,
    read_json,
    write_json,
)
from agentic.installer.config import resolve_install_memory_dir
from agentic.installer.env import record_manifest, set_user_env, update_shell_profile

MANAGED_ENV_SPECS: tuple[dict[str, str], ...] = (
    {
        "key": "AGENTIC_CONTEXT_DIR",
        "kind": "dir",
        "description": "AgenticContext repository directory",
    },
    {
        "key": "CLAUDE_GLOBAL_DIR",
        "kind": "dir",
        "description": "Legacy compatibility alias for AgenticContext directory",
    },
    {
        "key": "APPFORGE_MEMORY_DIR",
        "kind": "dir",
        "description": "Shared long-term memory store directory",
    },
    {
        "key": "AGENTIC_LOCAL_GUARDS_FILE",
        "kind": "file",
        "description": "Local private-terms and writable-subdirs config (JSON)",
    },
)
ENV_SPEC_BY_KEY: dict[str, dict[str, str]] = {s["key"]: s for s in MANAGED_ENV_SPECS}
_EXPORT_RE = re.compile(r'^\s*(?:export\s+)?([A-Z0-9_]+)=(?:"((?:\\.|[^"\\])*)"|\'([^\']*)\'|(\S+))\s*$')
_BLOCK_RE = re.compile(rf"{re.escape(BLOCK_START)}\n(.*?)\n{re.escape(BLOCK_END)}", re.DOTALL)
_SH_DQ_UNESCAPE_RE = re.compile(r'\\([\\"$`])')


def _norm_path_str(raw: str) -> str:
    return str(Path(raw).expanduser().resolve())


def default_env_value(
    key: str,
    home: Path,
    repo: Path = REPO,
    *,
    resolved: Mapping[str, str] | None = None,
    is_temp_home: bool = False,
    env: Mapping[str, str] | None = None,
) -> str:
    """Computes the default path for a single managed environment variable."""
    env_map = os.environ if env is None else env
    if key == "AGENTIC_CONTEXT_DIR":
        return str(repo.resolve())
    if key == "CLAUDE_GLOBAL_DIR":
        if resolved and resolved.get("AGENTIC_CONTEXT_DIR"):
            return str(resolved["AGENTIC_CONTEXT_DIR"])
        return str(repo.resolve())
    if key == "APPFORGE_MEMORY_DIR":
        return str(resolve_install_memory_dir(home, is_temp_home=is_temp_home))
    if key == "AGENTIC_LOCAL_GUARDS_FILE":
        xdg = "" if is_temp_home else str(env_map.get("XDG_CONFIG_HOME") or "").strip()
        cfg_root = Path(xdg).expanduser() if xdg else (home / ".config")
        return str((cfg_root / "agentic-context" / "local-guards.json").resolve())
    raise KeyError(f"unknown managed env var: {key}")


def default_env_map(
    home: Path,
    repo: Path = REPO,
    *,
    is_temp_home: bool = False,
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Returns default paths for all managed environment variables."""
    out: dict[str, str] = {}
    for spec in MANAGED_ENV_SPECS:
        k = spec["key"]
        out[k] = default_env_value(k, home, repo, resolved=out, is_temp_home=is_temp_home, env=env)
    return out


def _read_profile_env(home: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for name in (".zshrc", ".bashrc"):
        prof = home / name
        if not prof.is_file():
            continue
        try:
            text = prof.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        except OSError:
            continue
        m_blk = _BLOCK_RE.search(text)
        if not m_blk:
            continue
        for line in m_blk.group(1).splitlines():
            m_exp = _EXPORT_RE.match(line)
            if not m_exp:
                continue
            k = m_exp.group(1)
            if m_exp.group(2) is not None:
                val = _SH_DQ_UNESCAPE_RE.sub(r"\1", m_exp.group(2))
            elif m_exp.group(3) is not None:
                val = m_exp.group(3)
            else:
                val = m_exp.group(4) or ""
            if k in ENV_KEYS and val.strip() and k not in found:
                found[k] = val.strip()
    return found


def discover_local_env(
    home: Path,
    repo: Path = REPO,
    *,
    env: Mapping[str, str] | None = None,
    include_process_env: bool = True,
) -> dict[str, str]:
    """Reads existing local values across manifest, process env, Claude settings, and shell profile."""
    del repo  # kept in signature for caller symmetry
    sources: list[dict[str, str]] = []

    manifest_env = read_json(home / MANIFEST_REL).get("env_vars")
    if isinstance(manifest_env, dict):
        sources.append({str(k): str(v).strip() for k, v in manifest_env.items() if v is not None})

    if include_process_env:
        env_map = os.environ if env is None else env
        sources.append({k: str(env_map.get(k) or "").strip() for k in ENV_KEYS})

    claude_env = read_json(home / ".claude" / "settings.json").get("env")
    if isinstance(claude_env, dict):
        sources.append({str(k): str(v).strip() for k, v in claude_env.items() if v is not None})

    sources.append(_read_profile_env(home))

    found: dict[str, str] = {}
    for k in ENV_KEYS:
        for src in sources:
            val = src.get(k, "")
            if val:
                found[k] = val
                break
    return found


def _existing_start_dir(initial: Path | None, kind: str) -> Path:
    cand = initial.expanduser() if initial is not None else Path.home()
    if kind == "file":
        cand = cand.parent
    cur = cand
    while True:
        try:
            if cur.is_dir():
                return cur
        except OSError:
            pass
        if cur.parent == cur:
            break
        cur = cur.parent
    return Path.home()


def _pick_macos(title: str, kind: str, start_dir: Path, default_name: str) -> tuple[str | None, str | None]:
    if not shutil.which("osascript"):
        return None, "osascript not found on macOS"
    if kind == "file":
        script = (
            "on run argv\n"
            "  set p to item 1 of argv\n"
            "  set s to item 2 of argv\n"
            "  set n to item 3 of argv\n"
            "  set chosen to choose file name with prompt p default name n default location (POSIX file s)\n"
            "  return POSIX path of chosen\n"
            "end run"
        )
        args = ["osascript", "-e", script, "--", title, str(start_dir), default_name]
    else:
        script = (
            "on run argv\n"
            "  set p to item 1 of argv\n"
            "  set s to item 2 of argv\n"
            "  set chosen to choose folder with prompt p default location (POSIX file s)\n"
            "  return POSIX path of chosen\n"
            "end run"
        )
        args = ["osascript", "-e", script, "--", title, str(start_dir)]
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"file explorer failed: {exc}"
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        if "-128" in err or "user canceled" in err.lower() or "cancelled" in err.lower():
            return None, "cancelled"
        return None, err or "file explorer failed"
    picked = res.stdout.strip()
    return (picked.rstrip("/") or picked, None) if picked else (None, "cancelled")


def _pick_windows(title: str, kind: str, start_dir: Path, default_name: str) -> tuple[str | None, str | None]:
    ps_exe = shutil.which("powershell") or shutil.which("pwsh")
    if not ps_exe:
        return None, "PowerShell not found for Windows file explorer"
    if kind == "file":
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true; $owner.ShowInTaskbar = $false; "
            "$dlg = New-Object System.Windows.Forms.SaveFileDialog; "
            "$dlg.Title = $env:_AC_PICK_TITLE; "
            "$dlg.InitialDirectory = $env:_AC_PICK_START; "
            "$dlg.FileName = $env:_AC_PICK_NAME; "
            "$dlg.Filter = 'JSON files (*.json)|*.json|All files (*.*)|*.*'; "
            "$dlg.OverwritePrompt = $false; $dlg.CreatePrompt = $false; $dlg.CheckFileExists = $false; "
            "if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.FileName }; "
            "$owner.Dispose()"
        )
    else:
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true; $owner.ShowInTaskbar = $false; "
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$dlg.Description = $env:_AC_PICK_TITLE; "
            "$dlg.SelectedPath = $env:_AC_PICK_START; "
            "$dlg.ShowNewFolderButton = $true; "
            "if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }; "
            "$owner.Dispose()"
        )
    ps_cmd = (
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
        + ps_cmd
    )
    sub_env = {
        **os.environ,
        "_AC_PICK_TITLE": title,
        "_AC_PICK_START": str(start_dir),
        "_AC_PICK_NAME": default_name,
    }
    try:
        res = subprocess.run(
            [ps_exe, "-NoProfile", "-STA", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=sub_env,
            timeout=300,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"file explorer failed: {exc}"
    if res.returncode != 0:
        return None, (res.stderr or res.stdout or "file explorer failed").strip()
    picked = res.stdout.strip()
    return (picked, None) if picked else (None, "cancelled")


def _pick_linux(title: str, kind: str, start_dir: Path, default_name: str) -> tuple[str | None, str | None]:
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None, "no GUI file explorer available in this session"
    if shutil.which("zenity"):
        cmd = ["zenity", "--file-selection", "--title", title]
        if kind == "file":
            cmd.extend(["--save", "--filename", str(start_dir / default_name)])
        else:
            cmd.extend(["--directory", "--filename", f"{str(start_dir).rstrip('/')}/"])
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, f"file explorer failed: {exc}"
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip(), None
        if res.returncode == 1:
            return None, "cancelled"
        return None, (res.stderr or "zenity failed").strip()
    if shutil.which("kdialog"):
        cmd = (
            ["kdialog", "--title", title, "--getsavefilename", str(start_dir / default_name)]
            if kind == "file"
            else ["kdialog", "--title", title, "--getexistingdirectory", str(start_dir)]
        )
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, f"file explorer failed: {exc}"
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip(), None
        if res.returncode == 1:
            return None, "cancelled"
        return None, (res.stderr or "kdialog failed").strip()
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        return None, "no GUI file explorer available in this session"
    try:
        root = tk.Tk()
        root.withdraw()
        try:
            if kind == "file":
                picked = filedialog.asksaveasfilename(
                    title=title,
                    initialdir=str(start_dir),
                    initialfile=default_name,
                    confirmoverwrite=False,
                    filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
                )
            else:
                picked = filedialog.askdirectory(title=title, initialdir=str(start_dir))
        finally:
            root.destroy()
        return (str(picked), None) if picked else (None, "cancelled")
    except (tk.TclError, OSError, RuntimeError):
        return None, "no GUI file explorer available in this session"


def pick_path_in_explorer(title: str, kind: str = "dir", initial: Path | None = None) -> tuple[str | None, str | None]:
    """Opens the OS-native folder/file dialog and returns (picked_path, error_or_cancelled)."""
    start_dir = _existing_start_dir(initial, kind)
    default_name = initial.name if (kind == "file" and initial is not None and initial.name) else "local-guards.json"
    if sys.platform == "darwin":
        return _pick_macos(title, kind, start_dir, default_name)
    if os.name == "nt":
        return _pick_windows(title, kind, start_dir, default_name)
    return _pick_linux(title, kind, start_dir, default_name)


def _warn_if_suspicious(key: str, val: str, print_fn: Callable[[str], None]) -> None:
    if key == "AGENTIC_CONTEXT_DIR" and not (Path(val) / "install.py").is_file():
        print_fn(f"  note: {val} does not contain install.py (continuing anyway).")


def prompt_env_var(
    spec: Mapping[str, str],
    default_val: str,
    *,
    current_val: str | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    picker_fn: Callable[..., tuple[str | None, str | None]] = pick_path_in_explorer,
) -> str:
    """Prompts user to pick default path (in parentheses), open OS file explorer, or keep/enter path."""
    key = spec["key"]
    kind = spec["kind"]
    desc = spec["description"]
    has_distinct_cur = bool(current_val and current_val != default_val)
    retry_mode = False

    print_fn(f"\nConfigure {key} ({desc}):")
    while True:
        print_fn(f"  1) Default ({default_val})")
        print_fn("  2) Choose location in file explorer" if not retry_mode else "  2) Retry file explorer")
        next_idx = 3
        manual_opt = ""
        keep_opt = ""
        if retry_mode:
            manual_opt = str(next_idx)
            print_fn(f"  {manual_opt}) Type path manually")
            next_idx += 1
        if has_distinct_cur and current_val:
            keep_opt = str(next_idx)
            print_fn(f"  {keep_opt}) Keep current ({current_val})")
        default_choice = keep_opt if has_distinct_cur else "1"
        try:
            choice = input_fn(f"Select [{default_choice}]: ").strip() or default_choice
        except (EOFError, KeyboardInterrupt):
            print_fn("")
            return current_val or default_val

        if choice == "1":
            _warn_if_suspicious(key, default_val, print_fn)
            return default_val
        if keep_opt and choice == keep_opt and current_val:
            _warn_if_suspicious(key, current_val, print_fn)
            return current_val
        if choice == "2":
            initial = Path(current_val or default_val)
            picked, err = picker_fn(f"Select {key} — {desc}", kind=kind, initial=initial)
            if picked:
                val = _norm_path_str(picked)
                _warn_if_suspicious(key, val, print_fn)
                return val
            print_fn(f"  File explorer did not select a path ({err or 'cancelled'}).")
            retry_mode = True
            continue
        if manual_opt and choice == manual_opt:
            try:
                typed = input_fn(f"Enter path for {key}: ").strip()
            except (EOFError, KeyboardInterrupt):
                print_fn("")
                return current_val or default_val
            if typed:
                val = _norm_path_str(typed)
                _warn_if_suspicious(key, val, print_fn)
                return val
            print_fn("  Path cannot be empty.")
            continue
        print_fn("  Invalid selection; enter one of the listed option numbers.")


def resolve_install_env_vars(
    home: Path,
    repo: Path = REPO,
    *,
    interactive: bool,
    use_defaults: bool = False,
    reconfigure: bool = False,
    is_temp_home: bool = False,
    env: Mapping[str, str] | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    picker_fn: Callable[..., tuple[str | None, str | None]] = pick_path_in_explorer,
) -> dict[str, str]:
    """Resolves all 4 managed env vars; prompts ONLY on missing vars (or all when reconfigure=True)."""
    existing = {} if is_temp_home else discover_local_env(home, repo, env=env)
    resolved: dict[str, str] = {}
    can_prompt = interactive and not use_defaults and not is_temp_home
    for spec in MANAGED_ENV_SPECS:
        k = spec["key"]
        dflt = default_env_value(k, home, repo, resolved=resolved, is_temp_home=is_temp_home, env=env)
        if not reconfigure and k in existing:
            resolved[k] = existing[k]
        elif can_prompt:
            cur = existing.get(k) if reconfigure else None
            resolved[k] = prompt_env_var(
                spec,
                dflt,
                current_val=cur,
                input_fn=input_fn,
                print_fn=print_fn,
                picker_fn=picker_fn,
            )
        else:
            resolved[k] = dflt
    return resolved


def apply_env_vars(
    home: Path,
    env_vars: Mapping[str, str],
    *,
    is_temp_home: bool = False,
    repo: Path = REPO,
    seed_memory: bool = True,
    sync_claude: bool = True,
    update_manifest: bool = True,
) -> dict[str, object]:
    """Seeds memory store if needed and persists managed env vars across OS profile, Claude settings, and manifest."""
    values = {k: str(v) for k, v in env_vars.items() if k in ENV_KEYS and str(v).strip()}
    mem_raw = values.get("APPFORGE_MEMORY_DIR")
    seeded = False
    if seed_memory and mem_raw:
        mem_dir = Path(mem_raw)
        seed_store = repo / "memory-engine" / "store"
        if mem_dir != seed_store and not mem_dir.exists() and seed_store.is_dir():
            shutil.copytree(seed_store, mem_dir)
            seeded = True

    prof: Path | None = None
    if os.name == "nt":
        if not is_temp_home:
            for k, v in values.items():
                set_user_env(k, v)
    else:
        if not is_temp_home:
            for k, v in values.items():
                os.environ[k] = v
        # Merge with existing manifest/profile env vars so partial updates never drop other keys.
        merged_profile = {**discover_local_env(home, repo, include_process_env=not is_temp_home), **values}
        prof = update_shell_profile(home, merged_profile)

    claude_settings = home / ".claude" / "settings.json"
    if sync_claude and claude_settings.is_file():
        data = read_json(claude_settings)
        c_env = data.setdefault("env", {})
        if isinstance(c_env, dict):
            for k, v in values.items():
                c_env[k] = Path(v).as_posix()
            write_json(claude_settings, data)

    if update_manifest:
        payload: dict[str, object] = {"env_vars": values}
        if prof is not None:
            payload["shell_profile"] = str(prof)
        record_manifest(home, payload)

    return {"env_vars": values, "shell_profile": prof, "seeded_memory": seeded}
