#!/usr/bin/env python3
"""Reverts AgenticContext configs, environment variables, launchers, tools, caches, and node_modules.

Preserves user-owned MCP servers, unrelated hooks, skills, settings keys, and shell profile lines.
`--home DIR` operates on DIR instead of the real home (for tests) and skips repo node_modules and live plugins.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import (  # noqa: E402
    ENV_KEYS,
    LAUNCHER_NAMES,
    MANAGED_HOOK_MARKERS,
    TOOL_NAMES,
    remove_if_empty,
    strip_managed_block as strip_shell_block,
)
from agentic.installer.uninstall import (  # noqa: E402
    clean_agy_cli_settings,
    clean_agy_hooks,
    clean_bins_and_caches,
    clean_claude_plugins,
    clean_claude_settings,
    clean_env,
    clean_git_hook,
    clean_mcp_file,
    clean_rules_and_skills,
    run_uninstall,
)

__all__ = [
    "ENV_KEYS",
    "LAUNCHER_NAMES",
    "MANAGED_HOOK_MARKERS",
    "TOOL_NAMES",
    "clean_agy_cli_settings",
    "clean_agy_hooks",
    "clean_bins_and_caches",
    "clean_claude_plugins",
    "clean_claude_settings",
    "clean_env",
    "clean_git_hook",
    "clean_mcp_file",
    "clean_rules_and_skills",
    "remove_if_empty",
    "strip_shell_block",
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", type=Path, help="operate on this folder instead of the real home (tests)")
    ap.add_argument("--keep-node-modules", action="store_true", help="keep repo node_modules/")
    ap.add_argument("--keep-tools", action="store_true", help="keep rtk, trivy, and opengrep binaries in ~/.local/bin")
    ap.add_argument("--keep-manifest", action="store_true", help="keep install-manifest.json for outer scripts")
    args = ap.parse_args()
    home = (args.home or Path.home()).resolve()

    run_uninstall(
        home=home,
        custom_home=bool(args.home),
        keep_node_modules=args.keep_node_modules,
        keep_tools=args.keep_tools,
        keep_manifest=args.keep_manifest,
    )
    print("Uninstalled AgenticContext user configs, env/profile entries, launchers, and caches.")


if __name__ == "__main__":
    main()
