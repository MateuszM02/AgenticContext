#!/usr/bin/env python3
"""Unified CLI for AgenticContext: update, version, status, doctor, memory, security-scan, plugin, and completions."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.cli_commands import (  # noqa: E402
    _run_install_py,
    cmd_browser,
    cmd_budget,
    cmd_completion,
    cmd_coverage,
    cmd_env,
    cmd_extensions,
    cmd_harden_repo,
    cmd_impact,
    cmd_lint_os,
    cmd_log,
    cmd_mcp,
    cmd_repo,
    cmd_skills,
    cmd_status,
    cmd_tools,
    cmd_update as _cmd_update_impl,
    cmd_usage,
    cmd_version,
    run_uninstall_subcmd,
)
from agentic.common import ensure_homebrew_path  # noqa: E402

ensure_homebrew_path()

USAGE_HELP = """\
Usage: agentic-context <command> [options]
Cross-agent setup for Claude Code, Antigravity, Codex, Copilot, and Cursor (rules, skills, hooks, memory, and scanners).

  help [command]                 show this list (also: -h, --help)
  version [--json]               show VERSION, git commit/branch, and install manifest check
  update [--dry-run] [--force]   pull updates from git and re-run install.py
  status [--json]                show memory store, installed configs/plugins, git hook, and conflicts
  doctor [--fix] [--json]        run diagnostics (with --fix to auto-repair safe drift)
  budget [--bench] [--json]      measure startup token footprint and hook latency across 5 agents
  usage [--refresh] [--json]     show cached quota remaining or configure `usage guard`
  harden-repo [REPO|--all]       protect default branch, lock Actions token, and enable secret scanning
  repo <tree|read> <owner/repo>  inspect remote GitHub repo tree or file without cloning (repos ext)
  skills <sync|list|search|get|install|lint|sources>
                                 discover, lint, and install agent skills/plugins (skills-hub ext)
  browser <open|snapshot|act|navigate|extract|tabs|cookies|stop>
                                 drive stealth Camoufox browser (stealth-browser ext)
  mcp serve [--home DIR]         run stdio JSON-RPC MCP server (mcp-bridge ext)
  tools [list|enable|disable]    inspect or toggle optional plugins and MCP servers
  extensions|ext [list|select|install|remove|info|confirm]
                                 manage use-case extension bundles
  env [list|edit|set|reset]      view or edit managed env var paths (default vs file explorer)
  memory <args...>               manage shared memory store (delegates to agent-memory)
  scan [PATH] [--all]            run offline Trivy + Opengrep scan (delegates to security-scan)
  lint-os [PATH...] [--shells] [--completions] [--json]
                                 scan Python, shell/.ps1 AST/BOM, and 3-shell completions
  impact <PATH...> [--json]      show importers, test/frozen-test refs, monkeypatches, CI buckets
  coverage [--json-in F|--run]   rank uncovered files/functions from coverage.py output
  log <search|section|line> F    slice large text logs or JSONL transcripts without ad-hoc scripts
  sync-prefs [--check|--write]   check or update chat/preferences.md from global.md
  build-plugin [args...]         build and validate Antigravity plugin bundle
  install [args...]              run install.py (--antigravity-plugin, --with-git-hook, --home DIR)
  uninstall [args...]            run interactive uninstaller (--yes, --keep-tools, --keep-system-deps)
  completion <zsh|bash|pwsh>     print shell tab-completion script

Global flags:
  -h, --help                     show this help message and exit
  --version                      show VERSION and exit

Examples:
  agentic-context status
  agentic-context doctor --fix
  agentic-context update --dry-run
  agentic-context memory recall "backup321"
  agentic-context scan .
"""

_PASS_THROUGH = {
    "memory": ("scripts/memory_store.py", False, ()),
    "scan": ("scripts/scan.py", False, ()),
    "doctor": ("scripts/doctor.py", False, ()),
    "sync-prefs": ("scripts/sync_chat_prefs.py", False, ("--check",)),
    "install": ("install.py", True, ()),
}
_HELP_TOPICS = {
    "memory", "scan", "lint-os", "impact", "coverage", "log", "doctor", "sync-prefs", "build-plugin", "install", "uninstall",
    "version", "update", "status", "budget", "usage", "harden-repo", "repo", "skills", "browser", "mcp", "tools", "extensions", "ext", "env", "completion",
}
_CMD_HANDLERS = {
    "version": cmd_version,
    "status": cmd_status,
    "budget": cmd_budget,
    "usage": cmd_usage,
    "harden-repo": cmd_harden_repo,
    "repo": cmd_repo,
    "skills": cmd_skills,
    "browser": cmd_browser,
    "mcp": cmd_mcp,
    "lint-os": cmd_lint_os,
    "impact": cmd_impact,
    "coverage": cmd_coverage,
    "log": cmd_log,
    "tools": cmd_tools,
    "extensions": cmd_extensions,
    "ext": cmd_extensions,
    "env": cmd_env,
    "completion": cmd_completion,
}


def _read_version_fast(repo: Path = REPO) -> str:
    vf = repo / "VERSION"
    if vf.is_file():
        val = vf.read_text(encoding="utf-8", errors="replace").strip()
        if val:
            return val
    return "0.0.0"


def cmd_update(
    args: argparse.Namespace,
    repo: Path = REPO,
    home: Path | None = None,
    emit: Callable[[str], None] = print,
) -> int:
    return _cmd_update_impl(args, repo=repo, home=home, emit=emit, run_install=_run_install_py)


def _delegate(script_rel: str, forward_args: list[str], cwd: Path | None = None) -> int:
    return subprocess.run(
        [sys.executable, "-I", str(REPO / script_rel), *forward_args],
        cwd=str(cwd or Path.cwd()),
    ).returncode


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="agentic-context")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("version").add_argument("--json", action="store_true")

    p_upd = sub.add_parser("update")
    p_upd.add_argument("--dry-run", action="store_true")
    p_upd.add_argument("--force", action="store_true")
    p_upd.add_argument("-y", "--yes", "--defaults", dest="defaults", action="store_true",
                       help="accept default locations for newly added env vars without prompting")
    p_upd.add_argument("--antigravity-plugin", action="store_true")
    p_upd.add_argument("--with-git-hook", action="store_true")

    sub.add_parser("status").add_argument("--json", action="store_true")

    p_bg = sub.add_parser("budget")
    p_bg.add_argument("--home", type=Path, help="inspect configs under this folder instead of HOME")
    p_bg.add_argument("--bench", action="store_true", help="run 3-iteration median hook latency benchmark")
    p_bg.add_argument("--json", action="store_true")

    p_us = sub.add_parser("usage")
    p_us.add_argument("action", nargs="?", choices=("guard",), help="optional subcommand: guard")
    p_us.add_argument("guard_action", nargs="?", choices=("status", "enable", "disable"), default="status", help="quota guard action")
    p_us.add_argument("--provider", choices=("all", "agy", "claude", "codex", "cursor"), default="all")
    p_us.add_argument("--refresh", action="store_true", help="synchronously refresh Antigravity quota via `agy usage --json`")
    p_us.add_argument("--weekly", type=float, help="weekly remaining percentage cutoff (0.1-95.0) for `usage guard enable`")
    p_us.add_argument("--session", type=float, help="5h session remaining percentage cutoff (0.1-95.0) for `usage guard enable`")
    p_us.add_argument("--mode", choices=("notify", "ask"), help="quota guard mode: notify (default) or ask")
    p_us.add_argument("--home", type=Path, help="manage settings.json under this folder instead of HOME")
    p_us.add_argument("--json", action="store_true")

    p_hr = sub.add_parser("harden-repo")
    p_hr.add_argument("repo", nargs="?", help="GitHub repository in OWNER/REPO format (defaults to current origin)")
    p_hr.add_argument("--all", action="store_true", help="harden all non-archived repositories you own")
    p_hr.add_argument("--visibility", choices=("all", "public", "private"), default="all", help="filter for --all")
    p_hr.add_argument("--dry-run", action="store_true", help="preview changes without modifying GitHub settings")
    p_hr.add_argument("--json", action="store_true")

    p_rp = sub.add_parser("repo")
    p_rp.add_argument("action", choices=("tree", "read", "ml-search", "setup-models"))
    p_rp.add_argument("target", nargs="?", default="", help="owner/repo, search need, or model profile")
    p_rp.add_argument("file_path", nargs="?", help="file path inside repo (for read)")
    p_rp.add_argument("--path", default="", help="subfolder path (for tree)")
    p_rp.add_argument("--ref", default="HEAD", help="branch, tag, or commit SHA")
    p_rp.add_argument("--recursive", action="store_true", help="list whole subtree")
    p_rp.add_argument("--limit", type=int, default=500, help="max tree entries")
    p_rp.add_argument("--offset", type=int, default=0, help="character offset (for read)")
    p_rp.add_argument("--max-chars", type=int, default=40000, help="max chars per read chunk")
    p_rp.add_argument("--language", help="language filter (for ml-search)")
    p_rp.add_argument("--min-stars", type=int, help="minimum stars (for ml-search)")
    p_rp.add_argument("--pushed-within", type=int, help="pushed within N days (for ml-search)")
    p_rp.add_argument("--profile", choices=("small", "balanced", "best"), help="model profile (for ml-search)")
    p_rp.add_argument("--no-ext-check", action="store_true", help="bypass installed extension check")
    p_rp.add_argument("--json", action="store_true")

    p_sk = sub.add_parser("skills")
    p_sk.add_argument("action", choices=("sync", "list", "search", "get", "install", "lint", "sources"))
    p_sk.add_argument("args", nargs="*", help="query, id, path, or source arguments")
    p_sk.add_argument("--kind", choices=("skill", "plugin", "command", "agent", "mcp"))
    p_sk.add_argument("--source", help="filter by source key")
    p_sk.add_argument("--limit", type=int, default=15)
    p_sk.add_argument("--force", action="store_true", help="force re-sync even if unchanged")
    p_sk.add_argument("--client", choices=("claude", "agy", "gemini", "codex", "copilot", "vscode", "cursor", "generic", "rulesync"), default="claude")
    p_sk.add_argument("--scope", choices=("user", "project"), default="user")
    p_sk.add_argument("--overwrite", action="store_true")
    p_sk.add_argument("--accept-risks", action="store_true")
    p_sk.add_argument("--no-ext-check", action="store_true")
    p_sk.add_argument("--json", action="store_true")

    p_br = sub.add_parser("browser")
    p_br.add_argument("action", choices=("open", "snapshot", "act", "navigate", "extract", "tabs", "cookies", "stop"))
    p_br.add_argument("args", nargs="*", help="arguments forwarded to stealth-browser CLI")

    p_mc = sub.add_parser("mcp")
    p_mc.add_argument("action", nargs="?", choices=("serve",), default="serve")
    p_mc.add_argument("--home", type=Path, help="resolve extensions and memory under this folder instead of HOME")
    p_mc.add_argument("--no-ext-check", action="store_true", help="expose all MCP tools without checking installed extensions")

    p_tl = sub.add_parser("tools")
    p_tl.add_argument("action", nargs="?", choices=("list", "enable", "disable"), default="list")
    p_tl.add_argument("name", nargs="?", help="tool/plugin/MCP name for enable/disable")
    p_tl.add_argument("--agent", choices=("all", "agy", "claude", "codex", "copilot", "cursor", "vscode"), default="all")
    p_tl.add_argument("--home", type=Path, help="manage configs under this folder instead of HOME")
    p_tl.add_argument("--json", action="store_true")

    p_ex = sub.add_parser("extensions", aliases=["ext"])
    p_ex.add_argument("action", nargs="?", choices=("list", "select", "install", "remove", "info", "confirm"), default="list")
    p_ex.add_argument("ids", nargs="*", help="extension id(s) or confirm sub-action (status|reset|skip)")
    p_ex.add_argument("-y", "--yes", action="store_true", help="approve extension changes without prompting")
    p_ex.add_argument("--ask", action="store_true", help="always ask for confirmation even if skip_extension_confirm is set")
    p_ex.add_argument("--purge", action="store_true", help="also delete extension caches and sidecar data on remove")
    p_ex.add_argument("--profile", choices=("small", "balanced", "best"), help="model profile for ml-repo-search")
    p_ex.add_argument("--no-network", action="store_true", help="skip network/package-manager steps")
    p_ex.add_argument("--home", type=Path, help="manage extensions under this folder instead of HOME")
    p_ex.add_argument("--json", action="store_true")

    p_lo = sub.add_parser("lint-os")
    p_lo.add_argument("paths", nargs="*", help="files or directories to scan (default: cwd)")
    p_lo.add_argument("--shells", action="store_true", help="also check .sh/.zsh/.ps1 syntax, AST, BOM/CRLF, and PS 5.1 rules")
    p_lo.add_argument("--completions", action="store_true", help="run bash/zsh/pwsh completion smoke checks")
    p_lo.add_argument("--json", action="store_true")

    p_im = sub.add_parser("impact")
    p_im.add_argument("paths", nargs="+", help="target relative paths to analyze")
    p_im.add_argument("--json", action="store_true")

    p_cv = sub.add_parser("coverage")
    p_cv.add_argument("--json-in", help="existing coverage.json path to analyze")
    p_cv.add_argument("--run", action="store_true", help="run tests under coverage.py first")
    p_cv.add_argument("--cmd", help="test command to execute when --run is set")
    p_cv.add_argument("--venv", help="Python executable with coverage.py installed")
    p_cv.add_argument("--report", help="optional path to write coverage text report")
    p_cv.add_argument("--json-out", help="output path for generated coverage.json")
    p_cv.add_argument("--min-miss", type=int, default=1, help="minimum missed lines to include")
    p_cv.add_argument("--top", type=int, default=30, help="max files/blocks to show")
    p_cv.add_argument("--by-fn", action="store_true", help="group contiguous missed blocks by AST function")
    p_cv.add_argument("--json", action="store_true")

    p_lg = sub.add_parser("log")
    lg_sub = p_lg.add_subparsers(dest="log_action", required=True)
    p_ls = lg_sub.add_parser("search")
    p_ls.add_argument("file", help="log or .jsonl file path")
    p_ls.add_argument("pattern", help="regex pattern to find")
    p_ls.add_argument("-i", "--ignore-case", action="store_true")
    p_ls.add_argument("-C", "--context", type=int, default=2)
    p_ls.add_argument("--limit", type=int, default=20)
    p_ls.add_argument("--max-chars", type=int, default=300)
    p_ls.add_argument("--json", action="store_true")
    p_lsec = lg_sub.add_parser("section")
    p_lsec.add_argument("file", help="log file path")
    p_lsec.add_argument("--start", required=True, help="start marker substring")
    p_lsec.add_argument("--end", help="end marker substring (defaults to '<== [' for '==> [')")
    p_lsec.add_argument("--max-lines", type=int, default=120)
    p_ll = lg_sub.add_parser("line")
    p_ll.add_argument("file", help="log or .jsonl file path")
    p_ll.add_argument("line_no", type=int, help="1-based line number")
    p_ll.add_argument("--field", help="JSON field name to extract on .jsonl files")
    p_ll.add_argument("--max-chars", type=int, default=0)

    p_ev = sub.add_parser("env")
    p_ev.add_argument("action", nargs="?", choices=("list", "edit", "set", "reset"), default="list")
    p_ev.add_argument("var", nargs="?", help="managed env var name")
    p_ev.add_argument("value", nargs="?", help="target path for `env set <VAR> <VALUE>`")
    p_ev.add_argument("--browse", action="store_true", help="choose path in the OS-native file explorer")
    p_ev.add_argument("--default", dest="use_default", action="store_true", help="set variable to its default path")
    p_ev.add_argument("--home", type=Path, help="manage configs under this folder instead of HOME")
    p_ev.add_argument("--json", action="store_true")

    sub.add_parser("completion").add_argument("shell", choices=("zsh", "bash", "pwsh"))
    return ap


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw or raw[0] in ("-h", "--help"):
        print(f"agentic-context v{_read_version_fast(REPO)}\n{USAGE_HELP}", end="")
        return 0
    if raw[0] == "--version":
        print(f"agentic-context v{_read_version_fast(REPO)}")
        return 0

    subcmd, rest = raw[0], raw[1:]
    if subcmd in _PASS_THROUGH:
        script_rel, use_repo_cwd, default_args = _PASS_THROUGH[subcmd]
        return _delegate(script_rel, rest or list(default_args), cwd=REPO if use_repo_cwd else None)
    if subcmd == "uninstall":
        return run_uninstall_subcmd(rest, repo=REPO)
    if subcmd == "build-plugin":
        has_out = "--out" in rest or any(a.startswith("--out=") for a in rest)
        if not has_out and "-h" not in rest and "--help" not in rest:
            rest = ["--out", str(Path.home() / ".gemini" / "config" / "plugins" / "agentic-context"), "--validate", *rest]
        return _delegate("scripts/build_plugin.py", rest, cwd=REPO)
    if subcmd == "help":
        if rest and rest[0] in _HELP_TOPICS:
            return main([rest[0], "--help"])
        return main(["-h"])

    args = _build_parser().parse_args(raw)
    if args.cmd == "update":
        return cmd_update(args)
    handler = _CMD_HANDLERS.get(args.cmd)
    return handler(args) if handler else 0


if __name__ == "__main__":
    raise SystemExit(main())
