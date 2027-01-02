"""Installs AgenticContext for the current user. Safe to rerun after `git pull`.

1. Regenerates the memory-archive skill from memory-engine/store.
2. Installs the pinned, non-deprecated npm tools (package-lock.json) into node_modules/ (refuses deprecated packages).
3. Sets AGENTIC_CONTEXT_DIR, CLAUDE_GLOBAL_DIR (compat alias), and APPFORGE_MEMORY_DIR (user env / shell profile
   and Claude Code settings); installs RTK, Trivy and Opengrep into ~/.local/bin, Opengrep's rules into
   ~/.cache/agentic-context, launchers in ~/.local/bin, and records state via record_manifest.
4. Runs rulesync, which writes rules, skills, MCP servers and hooks for every target in rulesync.jsonc.
5. Merges claude/settings.json into ~/.claude/settings.json and installs the Claude Code plugins it enables.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import (  # noqa: E402
    BACKUP_REPO,
    MANIFEST_REL,
    SERVERS,
    deep_merge as merge,
    ensure_homebrew_path,
    mcp_servers_of,
    out_cmd as out,
    read_json,
    run_cmd as run,
    sha256,
    strip_jsonc,
    upsert_managed_block,
    write_lf,
)
from agentic.extensions import (  # noqa: E402
    EXTENSIONS,
    confirm_extension_changes,
    get_installed_extensions,
    install_extensions,
    remove_extensions,
    select_extensions_interactive,
    sync_installed_extensions,
    validate_extension_ids,
)
from agentic.installer import (  # noqa: E402
    CORE_PINNED_TOOLS,
    RULES,
    apply_env_vars,
    bin_path,
    confirm_first_install_deps,
    ensure_node_modules,
    ensure_rules,
    ensure_tool,
    extract_rules,
    extract_tar_binary,
    fetch_backup,
    install_completions,
    install_git_precommit,
    is_first_install,
    launcher,
    link_commands,
    load_deps as deps,
    macos_asset,
    managed_permission_denies,
    merge_claude_settings,
    notify_new_core_deps,
    parse_release_notes,
    plan_missing_core_deps,
    read_git_head_info,
    read_version,
    record_manifest,
    resolve_install_env_vars,
    restore_user_permissions,
    rulesync_generate,
    snapshot_user_permissions,
    stage_antigravity_plugin,
    statusline_command,
    update_shell_profile,
    user_bin,
)
from agentic.rules_gen import hook_command, render_machine_rules  # noqa: E402

__all__ = [
    "BACKUP_REPO",
    "MANIFEST_REL",
    "RULES",
    "SERVERS",
    "bin_path",
    "deps",
    "extract_rules",
    "extract_tar_binary",
    "fetch_backup",
    "hook_command",
    "launcher",
    "macos_asset",
    "main",
    "managed_permission_denies",
    "mcp_servers_of",
    "merge",
    "read_json",
    "render_machine_rules",
    "restore_user_permissions",
    "sha256",
    "snapshot_user_permissions",
    "statusline_command",
    "strip_jsonc",
    "update_shell_profile",
    "upsert_managed_block",
    "write_lf",
]

ensure_homebrew_path()


def _setup_local_env_and_tools(home: Path, env_vars: dict[str, str]) -> tuple[dict[str, str], list[str], list[str], Path | None]:
    applied = apply_env_vars(
        home,
        env_vars,
        repo=REPO,
        seed_memory=True,
        sync_claude=False,
        update_manifest=False,
    )
    if applied["seeded_memory"]:
        print(f"seeded synced memory store: {env_vars['APPFORGE_MEMORY_DIR']}")
    prof: Path | None = applied["shell_profile"]  # type: ignore[assignment]
    if prof:
        print(f"updated shell profile: {prof}")
    bin_dir = user_bin()
    installed_bins = [got for tool in CORE_PINNED_TOOLS if (got := ensure_tool(tool, bin_dir))]
    ensure_rules()
    link_commands(bin_dir)
    ext = ".cmd" if os.name == "nt" else ""
    installed_bins.extend(f"{c}{ext}" for c in (*SERVERS, "agentic-context", "security-scan", "agent-memory", "agentic-doctor"))
    return env_vars, installed_bins, [], prof


def _configure_antigravity_plugin_state(home: Path, as_plugin: bool) -> Path | None:
    if as_plugin:
        return stage_antigravity_plugin(home)
    stale_plug = home / ".gemini" / "config" / "plugins" / "agentic-context"
    if stale_plug.exists():
        shutil.rmtree(stale_plug, ignore_errors=True)
        try:
            stale_plug.parent.rmdir()
        except OSError:
            pass
    return None


def _install_claude_plugins(plugins: list[str]) -> list[str]:
    claude_exe = shutil.which("claude")
    if not claude_exe:
        return []
    installed = out(claude_exe, "plugin", "list")
    added: list[str] = []
    for p in plugins:
        if p not in installed:
            run(claude_exe, "plugin", "install", p)
            added.append(p)
    return added


def _record_and_print_release_notes(
    home: Path,
    env_vars: dict[str, str],
    installed_bins: list[str],
    installed_optional_clis: list[str],
    installed_plugins: list[str],
    prof: Path | None,
    agy_plugin_dir: Path | None,
    git_hooks_dir: Path | None,
    quiet_notes: bool,
) -> None:
    prev_manifest = read_json(home / MANIFEST_REL)
    prev_ver = str(prev_manifest.get("version") or "")
    prev_sha = str(prev_manifest.get("commit") or "")
    cur_ver = read_version()
    git_info = read_git_head_info()
    record_manifest(home, {
        "version": cur_ver,
        "commit": git_info["commit"],
        "branch": git_info["branch"],
        "repo_dir": str(REPO),
        "env_vars": env_vars,
        "bin_files": installed_bins,
        "optional_clis": sorted(set(prev_manifest.get("optional_clis") or []) | set(installed_optional_clis)),
        "cache_dirs": [str(RULES)],
        "shell_profile": str(prof) if prof else None,
        "claude_plugins": installed_plugins,
        "antigravity_plugin": str(agy_plugin_dir) if agy_plugin_dir else None,
        "git_hooks_dir": str(git_hooks_dir) if git_hooks_dir else None,
    })
    if quiet_notes:
        return
    notes = parse_release_notes(REPO / "CHANGELOG.md", prev_ver, cur_ver)
    if not notes and prev_ver == cur_ver and prev_sha and git_info["commit"] and prev_sha != git_info["commit"]:
        log_txt = out("git", "-C", str(REPO), "log", "--format=%s (%h)", f"{prev_sha}..HEAD")
        notes = [ln.strip() for ln in log_txt.splitlines() if ln.strip()]
    if notes:
        print("\nWhat's new:")
        for item in notes:
            print(f"  - {item}")


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", type=Path, help="write config into this folder instead of the real home (tests)")
    ap.add_argument("--antigravity-plugin", action="store_true",
                    help="install Antigravity bundle as ~/.gemini/config/plugins/agentic-context/ without loose IDE duplicates")
    ap.add_argument("--with-git-hook", action="store_true",
                    help="install global git pre-commit hook (~/.config/agentic-context/git-hooks) in ~/.gitconfig")
    ap.add_argument("-y", "--yes", "--defaults", dest="defaults", action="store_true",
                    help="accept default locations and Core dependency installs without prompting")
    ap.add_argument("--deps-approved", action="store_true",
                    help="skip first-install Core dependency prompt (already approved in wrapper)")
    ap.add_argument("--reconfigure-env", action="store_true",
                    help="re-prompt all managed env vars (default vs OS file explorer)")
    ap.add_argument("--extensions", default="",
                    help="comma-separated extension IDs to install (non-interactive)")
    ap.add_argument("--all-extensions", action="store_true",
                    help="install all optional extensions")
    ap.add_argument("--select-extensions", action="store_true",
                    help="open interactive extension multi-select picker")
    ap.add_argument("--quiet-notes", action="store_true",
                    help="suppress release-note output (used by agentic-context update)")
    return ap.parse_args()


def _check_core_deps_gate(home: Path, args: argparse.Namespace, first_inst: bool, interactive: bool) -> None:
    if args.home:
        return
    missing_core = plan_missing_core_deps(home, home / ".local" / "bin", repo=REPO)
    if first_inst:
        if not args.deps_approved and not confirm_first_install_deps(
            missing_core,
            interactive=interactive,
            auto_approve=args.defaults,
        ):
            sys.exit(1)
    elif missing_core:
        notify_new_core_deps(missing_core)


def _ensure_memory_archive(args: argparse.Namespace) -> None:
    archive_index = REPO / ".rulesync" / "skills" / "memory-archive" / "references" / "INDEX.md"
    if args.home and archive_index.is_file():
        return
    scripts_dir = str(REPO / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import build_archive  # type: ignore

    build_archive.main()


def _apply_extension_flags(args: argparse.Namespace, home: Path, first_inst: bool, interactive: bool) -> None:
    eff_bin = home / ".local" / "bin"
    run_net = not bool(args.home)
    current_exts = set(get_installed_extensions(home))
    if args.all_extensions:
        install_extensions([s.id for s in EXTENSIONS], home, bin_dir=eff_bin, run_network=run_net, repo=REPO)
    elif args.extensions:
        wanted = validate_extension_ids([x.strip() for x in args.extensions.split(",") if x.strip()])
        to_add = [e for e in wanted if e not in current_exts]
        if to_add and confirm_extension_changes(to_add, [], home=home, auto_yes=(args.defaults or not interactive)) != "no":
            install_extensions(to_add, home, bin_dir=eff_bin, run_network=run_net, repo=REPO)
    elif interactive and (first_inst or args.select_extensions):
        picked = select_extensions_interactive(current_exts, first_install=first_inst, home=home)
        if picked is not None:
            to_add = [s.id for s in EXTENSIONS if s.id in picked and s.id not in current_exts]
            to_rm = [s.id for s in EXTENSIONS if s.id not in picked and s.id in current_exts]
            if to_add:
                install_extensions(to_add, home, bin_dir=eff_bin, run_network=run_net, repo=REPO)
            if to_rm:
                remove_extensions(to_rm, home, bin_dir=eff_bin, run_system=run_net)
    elif not first_inst and current_exts:
        sync_installed_extensions(home, bin_dir=eff_bin, run_network=run_net)


def main() -> None:
    args = _parse_args()
    home = (args.home or Path.home()).resolve()
    first_inst = is_first_install(home)
    interactive = (
        sys.stdin.isatty()
        and not args.defaults
        and os.environ.get("AGENTIC_CONTEXT_AUTO_INSTALL") != "1"
        and not args.home
    )
    _check_core_deps_gate(home, args, first_inst, interactive)
    resolved_env = resolve_install_env_vars(
        home,
        REPO,
        interactive=interactive,
        use_defaults=args.defaults,
        reconfigure=args.reconfigure_env,
        is_temp_home=bool(args.home),
    )
    memory_dir = Path(resolved_env["APPFORGE_MEMORY_DIR"])

    _ensure_memory_archive(args)
    ensure_node_modules()
    env_vars, installed_bins, installed_optional_clis, prof = (
        ({}, [], [], None) if args.home else _setup_local_env_and_tools(home, resolved_env)
    )

    install_completions(home)
    rulesync_generate(home)
    agy_plugin_dir = _configure_antigravity_plugin_state(home, args.antigravity_plugin)
    plugins = merge_claude_settings(home, memory_dir, env_vars=resolved_env)
    git_hooks_dir = install_git_precommit(home) if args.with_git_hook else None
    installed_plugins = [] if args.home else _install_claude_plugins(plugins)
    if not args.home:
        _record_and_print_release_notes(
            home, env_vars, installed_bins, installed_optional_clis, installed_plugins,
            prof, agy_plugin_dir, git_hooks_dir, args.quiet_notes,
        )

    _apply_extension_flags(args, home, first_inst, interactive)

    # Re-stage Antigravity plugin if extensions ran rulesync generate and re-created loose files.
    if args.antigravity_plugin and get_installed_extensions(home):
        _configure_antigravity_plugin_state(home, True)

    print("\nDone. Restart Claude Code and Antigravity (IDE/CLI) so they pick up the changes.")
    print("Manage optional extensions any time with `agentic-context ext list` or `agentic-context ext select`.")
    print("Run `agentic-context help` or `agentic-doctor` any time to check health and commands.")


if __name__ == "__main__":
    main()
