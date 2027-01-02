"""Env subcommand implementation for scripts/agentic_cli.py."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Callable

from agentic import REPO


def _env_reload_hint(home: Path, print_fn: Callable[[str], None]) -> None:
    if os.name == "nt":
        print_fn("Saved to Windows User environment variables. Restart terminals and agents to pick up changes.")
    else:
        prof = ".zshrc" if (sys.platform == "darwin" or "zsh" in os.environ.get("SHELL", "")) else ".bashrc"
        print_fn(f"Saved. Run `source {home / prof}` and restart agents to pick up changes.")


def _env_list_rows(home: Path, repo: Path, is_temp_home: bool) -> list[dict[str, object]]:
    from agentic.installer.env_picker import MANAGED_ENV_SPECS, default_env_map, discover_local_env

    existing = discover_local_env(home, repo, include_process_env=not is_temp_home)
    defaults = default_env_map(home, repo, is_temp_home=is_temp_home)
    rows: list[dict[str, object]] = []
    for spec in MANAGED_ENV_SPECS:
        k = spec["key"]
        cur = existing.get(k) or ""
        dflt = defaults[k]
        effective = cur or dflt
        rows.append({
            "key": k,
            "kind": spec["kind"],
            "description": spec["description"],
            "value": cur,
            "default": dflt,
            "configured": bool(cur),
            "exists": Path(effective).expanduser().exists(),
        })
    return rows


def _env_edit_interactive(
    home: Path,
    repo: Path,
    target_var: str | None,
    *,
    is_temp_home: bool,
    input_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
    picker_fn,
) -> int:
    from agentic.installer.env_picker import (
        ENV_SPEC_BY_KEY,
        MANAGED_ENV_SPECS,
        apply_env_vars,
        default_env_value,
        discover_local_env,
        pick_path_in_explorer,
        prompt_env_var,
    )

    use_picker = picker_fn or pick_path_in_explorer
    existing = discover_local_env(home, repo, include_process_env=not is_temp_home)
    if target_var:
        if target_var not in ENV_SPEC_BY_KEY:
            print_fn(f"Error: unknown env var '{target_var}'. Valid: {', '.join(ENV_SPEC_BY_KEY)}")
            return 1
        dflt = default_env_value(target_var, home, repo, resolved=existing, is_temp_home=is_temp_home)
        new_val = prompt_env_var(
            ENV_SPEC_BY_KEY[target_var],
            dflt,
            current_val=existing.get(target_var),
            input_fn=input_fn,
            print_fn=print_fn,
            picker_fn=use_picker,
        )
        apply_env_vars(home, {target_var: new_val}, is_temp_home=is_temp_home, repo=repo, seed_memory=(target_var == "APPFORGE_MEMORY_DIR"))
        print_fn(f"Updated {target_var}={new_val}")
        _env_reload_hint(home, print_fn)
        return 0

    keys = [s["key"] for s in MANAGED_ENV_SPECS]
    updates: dict[str, str] = {}
    while True:
        merged = {**existing, **updates}
        print_fn("\nManaged AgenticContext environment variables:")
        for idx, spec in enumerate(MANAGED_ENV_SPECS, 1):
            k = spec["key"]
            cur = merged.get(k) or "(not set)"
            print_fn(f"  {idx}) {k} = {cur}")
        print_fn("  a) Edit all")
        print_fn("  q) Save and quit" if updates else "  q) Quit")
        try:
            choice = input_fn("Select [q]: ").strip().lower() or "q"
        except (EOFError, KeyboardInterrupt):
            print_fn("")
            break
        if choice == "q":
            break
        targets = keys if choice == "a" else ([keys[int(choice) - 1]] if choice.isdigit() and 1 <= int(choice) <= len(keys) else [])
        if not targets:
            print_fn("  Invalid selection.")
            continue
        for k in targets:
            dflt = default_env_value(k, home, repo, resolved=merged, is_temp_home=is_temp_home)
            val = prompt_env_var(
                ENV_SPEC_BY_KEY[k],
                dflt,
                current_val=merged.get(k),
                input_fn=input_fn,
                print_fn=print_fn,
                picker_fn=use_picker,
            )
            updates[k] = val
            merged[k] = val
    if updates:
        apply_env_vars(home, updates, is_temp_home=is_temp_home, repo=repo, seed_memory=("APPFORGE_MEMORY_DIR" in updates))
        _env_reload_hint(home, print_fn)
    return 0


def _cmd_env_list(
    args: argparse.Namespace,
    target_home: Path,
    repo: Path,
    is_temp_home: bool,
    print_fn: Callable[[str], None],
) -> int:
    rows = _env_list_rows(target_home, repo, is_temp_home)
    if getattr(args, "json", False):
        print_fn(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        status = "set" if row["configured"] else "default"
        exists = "exists" if row["exists"] else "missing"
        cur = row["value"] or f"(unset; default: {row['default']})"
        print_fn(f"{row['key']}: {cur} [{status}, {exists}]")
    return 0


def _cmd_env_set(
    args: argparse.Namespace,
    target_home: Path,
    repo: Path,
    is_temp_home: bool,
    var: str | None,
    value: object,
    print_fn: Callable[[str], None],
    picker_fn,
) -> int:
    from agentic.installer.env_picker import (
        ENV_SPEC_BY_KEY,
        apply_env_vars,
        default_env_value,
        discover_local_env,
        pick_path_in_explorer,
    )

    if not var or var not in ENV_SPEC_BY_KEY:
        print_fn(f"Error: set requires a valid variable name: {', '.join(ENV_SPEC_BY_KEY)}")
        return 1
    use_browse = bool(getattr(args, "browse", False))
    use_default = bool(getattr(args, "use_default", False))
    if sum((value is not None, use_browse, use_default)) != 1:
        print_fn("Error: specify exactly one of VALUE, --browse, or --default.")
        return 1
    existing = discover_local_env(target_home, repo, include_process_env=not is_temp_home)
    dflt = default_env_value(var, target_home, repo, resolved=existing, is_temp_home=is_temp_home)
    if use_default:
        new_val = dflt
    elif use_browse:
        use_picker = picker_fn or pick_path_in_explorer
        spec = ENV_SPEC_BY_KEY[var]
        picked, err = use_picker(f"Select {var} — {spec['description']}", kind=spec["kind"], initial=Path(existing.get(var) or dflt))
        if not picked:
            print_fn(f"Error: file explorer did not select a path ({err or 'cancelled'}).")
            return 1
        new_val = str(Path(picked).expanduser().resolve())
    else:
        new_val = str(Path(str(value)).expanduser().resolve())
    apply_env_vars(target_home, {var: new_val}, is_temp_home=is_temp_home, repo=repo, seed_memory=(var == "APPFORGE_MEMORY_DIR"))
    print_fn(f"Updated {var}={new_val}")
    _env_reload_hint(target_home, print_fn)
    return 0


def _cmd_env_reset(
    target_home: Path,
    repo: Path,
    is_temp_home: bool,
    var: str | None,
    print_fn: Callable[[str], None],
) -> int:
    from agentic.installer.env_picker import ENV_SPEC_BY_KEY, apply_env_vars, default_env_map

    defaults = default_env_map(target_home, repo, is_temp_home=is_temp_home)
    if var:
        if var not in ENV_SPEC_BY_KEY:
            print_fn(f"Error: unknown env var '{var}'. Valid: {', '.join(ENV_SPEC_BY_KEY)}")
            return 1
        updates = {var: defaults[var]}
    else:
        updates = defaults
    apply_env_vars(target_home, updates, is_temp_home=is_temp_home, repo=repo, seed_memory=("APPFORGE_MEMORY_DIR" in updates))
    for k, v in updates.items():
        print_fn(f"Reset {k}={v}")
    _env_reload_hint(target_home, print_fn)
    return 0


def cmd_env(
    args: argparse.Namespace,
    repo: Path = REPO,
    home: Path | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
    picker_fn=None,
) -> int:
    is_temp_home = bool(getattr(args, "home", None)) or home is not None
    target_home = (getattr(args, "home", None) or home or Path.home()).resolve()
    action = getattr(args, "action", None) or "list"
    var = getattr(args, "var", None)
    value = getattr(args, "value", None)

    if action == "list":
        return _cmd_env_list(args, target_home, repo, is_temp_home, print_fn)
    if action == "edit":
        return _env_edit_interactive(
            target_home, repo, var, is_temp_home=is_temp_home, input_fn=input_fn, print_fn=print_fn, picker_fn=picker_fn,
        )
    if action == "set":
        return _cmd_env_set(args, target_home, repo, is_temp_home, var, value, print_fn, picker_fn)
    if action == "reset":
        return _cmd_env_reset(target_home, repo, is_temp_home, var, print_fn)

    print_fn(f"Error: unknown env action '{action}'.")
    return 1
