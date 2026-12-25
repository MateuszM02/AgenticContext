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
from agentic.installer import (  # noqa: E402
    RULES,
    bin_path,
    ensure_antigravity_disabled_plugins,
    ensure_node_modules,
    ensure_optional_clis,
    ensure_rules,
    ensure_tool,
    ensure_web_research,
    extract_rules,
    extract_tar_binary,
    fetch_backup,
    install_completions,
    install_git_precommit,
    launcher,
    link_commands,
    load_deps as deps,
    macos_asset,
    managed_permission_denies,
    merge_claude_settings,
    parse_release_notes,
    read_git_head_info,
    read_version,
    record_manifest,
    resolve_install_memory_dir,
    restore_user_permissions,
    rulesync_generate,
    set_user_env,
    snapshot_user_permissions,
    stage_antigravity_plugin,
    statusline_command,
    update_shell_profile,
    user_bin,
)
from agentic.rules_gen import hook_command, render_machine_rules  # noqa: E402

ensure_homebrew_path()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", type=Path, help="write config into this folder instead of the real home (tests)")
    ap.add_argument("--antigravity-plugin", action="store_true",
                    help="install Antigravity bundle as ~/.gemini/config/plugins/agentic-context/ without loose IDE duplicates")
    ap.add_argument("--with-git-hook", action="store_true",
                    help="install global git pre-commit hook (~/.config/agentic-context/git-hooks) in ~/.gitconfig")
    ap.add_argument("--quiet-notes", action="store_true",
                    help="suppress release-note output (used by agentic-context update)")
    args = ap.parse_args()
    home = (args.home or Path.home()).resolve()
    memory_dir = resolve_install_memory_dir(home, bool(args.home))

    archive_index = REPO / ".rulesync" / "skills" / "memory-archive" / "references" / "INDEX.md"
    if not args.home or not archive_index.is_file():
        scripts_dir = str(REPO / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import build_archive  # type: ignore

        build_archive.main()
    ensure_node_modules()
    installed_bins, installed_plugins, prof = [], [], None
    env_vars: dict[str, str] = {}
    if not args.home:
        seed_store = REPO / "memory-engine" / "store"
        if memory_dir != seed_store and not memory_dir.exists() and seed_store.is_dir():
            shutil.copytree(seed_store, memory_dir)
            print(f"seeded synced memory store: {memory_dir}")
        env_vars = {
            "AGENTIC_CONTEXT_DIR": str(REPO),
            "CLAUDE_GLOBAL_DIR": str(REPO),
            "APPFORGE_MEMORY_DIR": str(memory_dir),
        }
        if os.name == "nt":
            for k, v in env_vars.items():
                set_user_env(k, v)
        else:
            for k, v in env_vars.items():
                os.environ[k] = v
            prof = update_shell_profile(home, env_vars)
            print(f"updated shell profile: {prof}")
        bin_dir = user_bin()
        for tool in deps()["tools"]:
            got = ensure_tool(tool, bin_dir)
            if got:
                installed_bins.append(got)
        ensure_rules()
        link_commands(bin_dir)
        wr_bin = ensure_web_research(home, bin_dir)
        if wr_bin:
            installed_bins.append(wr_bin)
        installed_optional_clis = ensure_optional_clis()
        ensure_antigravity_disabled_plugins(home, bin_dir, run_network=True)
        ext = ".cmd" if os.name == "nt" else ""
        installed_bins.extend([f"{c}{ext}" for c in (*SERVERS, "agentic-context", "security-scan", "agent-memory", "agentic-doctor", "ai-text-detect")])
    else:
        installed_optional_clis = []

    install_completions(home)
    rulesync_generate(home)
    if args.antigravity_plugin:
        agy_plugin_dir = stage_antigravity_plugin(home)
    else:
        agy_plugin_dir = None
        stale_plug = home / ".gemini" / "config" / "plugins" / "agentic-context"
        if stale_plug.exists():
            shutil.rmtree(stale_plug, ignore_errors=True)
            try:
                stale_plug.parent.rmdir()
            except OSError:
                pass

    plugins = merge_claude_settings(home, memory_dir)
    git_hooks_dir = install_git_precommit(home) if args.with_git_hook else None
    if not args.home and shutil.which("claude"):
        installed = out("claude", "plugin", "list")
        for p in plugins:
            if p not in installed:
                run("claude", "plugin", "install", p)
                installed_plugins.append(p)
    if not args.home:
        prev_manifest = read_json(home / MANIFEST_REL)
        prev_ver = str(prev_manifest.get("version") or "")
        prev_sha = str(prev_manifest.get("commit") or "")
        merged_opt_clis = sorted(set(prev_manifest.get("optional_clis") or []) | set(installed_optional_clis))
        cur_ver = read_version()
        git_info = read_git_head_info()
        record_manifest(home, {
            "version": cur_ver,
            "commit": git_info["commit"],
            "branch": git_info["branch"],
            "repo_dir": str(REPO),
            "env_vars": env_vars,
            "bin_files": installed_bins,
            "optional_clis": merged_opt_clis,
            "cache_dirs": [str(RULES)],
            "shell_profile": str(prof) if prof else None,
            "claude_plugins": installed_plugins,
            "antigravity_plugin": str(agy_plugin_dir) if agy_plugin_dir else None,
            "git_hooks_dir": str(git_hooks_dir) if git_hooks_dir else None,
        })
        if not args.quiet_notes:
            notes = parse_release_notes(REPO / "CHANGELOG.md", prev_ver, cur_ver)
            if not notes and prev_ver == cur_ver and prev_sha and git_info["commit"] and prev_sha != git_info["commit"]:
                log_txt = out("git", "-C", str(REPO), "log", "--format=%s (%h)", f"{prev_sha}..HEAD")
                notes = [ln.strip() for ln in log_txt.splitlines() if ln.strip()]
            if notes:
                print("\nWhat's new:")
                for item in notes:
                    print(f"  - {item}")
    print("\nDone. Restart Claude Code and Antigravity (IDE/CLI) so they pick up the changes.")
    print("Run `agentic-context help` or `agentic-doctor` any time to check health and commands.")
    print("First time on this machine: sign in to agensi via /mcp in Claude Code or MCP settings in Antigravity.")


if __name__ == "__main__":
    main()
