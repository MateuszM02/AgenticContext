"""CLI handlers for `agentic-context extensions` (alias `ext`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agentic import REPO
from agentic.extensions import (
    EXTENSIONS,
    EXT_BY_ID,
    confirm_extension_changes,
    format_extension_table,
    get_installed_extensions,
    install_extensions,
    load_user_settings,
    remove_extensions,
    save_user_settings,
    select_extensions_interactive,
    validate_extension_ids,
)


def _ext_info_dict(spec, installed: bool) -> dict:
    return {
        "id": spec.id,
        "installed": installed,
        "size_label": spec.size_label,
        "est_mb": spec.est_mb,
        "summary": spec.summary,
        "license": spec.license,
        "skills": list(spec.skills),
        "subagents": list(spec.subagents),
        "pinned_tools": list(spec.pinned_tools),
        "launchers": list(spec.launchers),
        "optional_clis": list(spec.optional_clis),
        "agy_disabled_plugins": list(spec.agy_disabled_plugins),
        "mcp_servers": list(spec.mcp_servers.keys()),
        "opt_in_mcps": list(spec.opt_in_mcps),
        "cli_commands": list(spec.cli_commands),
        "sidecar": spec.sidecar,
    }


def _cmd_ext_list(args: argparse.Namespace, home: Path) -> int:
    installed = set(get_installed_extensions(home))
    if args.json:
        print(json.dumps([_ext_info_dict(s, s.id in installed) for s in EXTENSIONS], indent=2))
    else:
        print(format_extension_table(installed))
    return 0


def _cmd_ext_info(args: argparse.Namespace, home: Path) -> int:
    if not args.ids:
        print("Error: ext info requires an extension id", file=sys.stderr)
        return 2
    eid = args.ids[0].strip()
    if eid not in EXT_BY_ID:
        print(f"Error: unknown extension {eid!r}", file=sys.stderr)
        return 2
    spec = EXT_BY_ID[eid]
    installed = eid in get_installed_extensions(home)
    data = _ext_info_dict(spec, installed)
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    print(f"{spec.id} ({'installed' if installed else 'not installed'}) — {spec.summary}")
    print(f"  Size:    {spec.size_label}")
    print(f"  License: {spec.license}")
    for key, label in (
        ("skills", "Skills"),
        ("subagents", "Subagents"),
        ("cli_commands", "CLI"),
        ("launchers", "Launchers"),
        ("optional_clis", "Opt CLIs"),
        ("pinned_tools", "Binaries"),
        ("agy_disabled_plugins", "AGY Plugs"),
        ("mcp_servers", "MCP"),
        ("opt_in_mcps", "Opt MCP"),
    ):
        vals = data[key]
        if vals:
            print(f"  {label:<10} {', '.join(vals)}")
    return 0


def _cmd_ext_confirm(args: argparse.Namespace, home: Path) -> int:
    sub = args.ids[0] if args.ids else "status"
    if sub == "reset":
        save_user_settings({"skip_extension_confirm": False}, home=home)
        print("Extension confirmation prompt re-enabled.")
        return 0
    if sub == "skip":
        save_user_settings({"skip_extension_confirm": True}, home=home)
        print("Extension confirmation prompt disabled (use --ask or `ext confirm reset` to restore).")
        return 0
    if sub == "status":
        skip = bool(load_user_settings(home).get("skip_extension_confirm"))
        print("skip_extension_confirm=" + ("true" if skip else "false"))
        return 0
    print(f"Error: unknown confirm action {sub!r} (expected status, reset, or skip)", file=sys.stderr)
    return 2


def _cmd_ext_select(
    args: argparse.Namespace,
    resolved_home: Path,
    bin_dir: Path,
    run_net: bool,
    repo: Path,
    installed: set[str],
) -> int:
    picked = select_extensions_interactive(
        installed,
        first_install=False,
        home=resolved_home,
        force_ask=bool(getattr(args, "ask", False)),
    )
    if picked is None:
        print("Cancelled.")
        return 0
    to_install = [s.id for s in EXTENSIONS if s.id in picked and s.id not in installed]
    to_remove = [s.id for s in EXTENSIONS if s.id not in picked and s.id in installed]
    if to_install:
        install_extensions(to_install, resolved_home, bin_dir=bin_dir, run_network=run_net, profile=args.profile, repo=repo)
    if to_remove:
        remove_extensions(to_remove, resolved_home, bin_dir=bin_dir, purge=args.purge, run_system=run_net)
    print(f"Updated extensions ({len(picked)} installed).")
    return 0


def _cmd_ext_install(
    args: argparse.Namespace,
    resolved_home: Path,
    bin_dir: Path,
    run_net: bool,
    repo: Path,
    installed: set[str],
    targets: list[str],
) -> int:
    to_install = [e for e in targets if e not in installed]
    if not to_install:
        print("All specified extensions are already installed.")
        return 0
    dec = confirm_extension_changes(
        to_install, [], home=resolved_home, auto_yes=bool(args.yes), force_ask=bool(args.ask),
    )
    if dec == "no":
        print("Cancelled.")
        return 1
    final = install_extensions(to_install, resolved_home, bin_dir=bin_dir, run_network=run_net, profile=args.profile, repo=repo)
    print(f"Installed: {', '.join(to_install)} ({len(final)} total installed).")
    return 0


def _cmd_ext_remove(
    args: argparse.Namespace,
    resolved_home: Path,
    bin_dir: Path,
    run_net: bool,
    installed: set[str],
    targets: list[str],
) -> int:
    to_remove = [e for e in targets if e in installed]
    if not to_remove:
        print("None of the specified extensions are currently installed.")
        return 0
    dec = confirm_extension_changes(
        [], to_remove, home=resolved_home, auto_yes=bool(args.yes), force_ask=bool(args.ask),
    )
    if dec == "no":
        print("Cancelled.")
        return 1
    final = remove_extensions(to_remove, resolved_home, bin_dir=bin_dir, purge=args.purge, run_system=run_net)
    print(f"Removed: {', '.join(to_remove)} ({len(final)} remaining).")
    return 0


def cmd_extensions(args: argparse.Namespace, repo: Path = REPO, home: Path | None = None) -> int:
    resolved_home = (home or (Path(args.home) if getattr(args, "home", None) else Path.home())).resolve()
    bin_dir = resolved_home / ".local" / "bin"
    action = args.action or "list"
    run_net = not bool(getattr(args, "no_network", False))

    if action == "list":
        return _cmd_ext_list(args, resolved_home)
    if action == "info":
        return _cmd_ext_info(args, resolved_home)
    if action == "confirm":
        return _cmd_ext_confirm(args, resolved_home)

    installed = set(get_installed_extensions(resolved_home))
    if action == "select":
        return _cmd_ext_select(args, resolved_home, bin_dir, run_net, repo, installed)

    try:
        targets = validate_extension_ids(list(args.ids or ()))
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if not targets:
        print(f"Error: ext {action} requires at least one extension id", file=sys.stderr)
        return 2

    if action == "install":
        return _cmd_ext_install(args, resolved_home, bin_dir, run_net, repo, installed, targets)
    if action == "remove":
        return _cmd_ext_remove(args, resolved_home, bin_dir, run_net, installed, targets)

    print(f"Error: unknown extensions action {action!r}", file=sys.stderr)
    return 2
