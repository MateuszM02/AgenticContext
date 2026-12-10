#!/usr/bin/env python3
"""Packages AgenticContext customizations into an Antigravity plugin bundle and validates its schema."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.plugin import (  # noqa: E402
    ALLOWED_PLUGIN_FIELDS,
    FLAT_HOOK_EVENTS,
    GROUPED_HOOK_EVENTS,
    MAX_RULES_BYTES,
    build_agent_markdown,
    build_plugin,
    validate_plugin,
)
from agentic.yaml_frontmatter import parse_simple_yaml, split_frontmatter, strip_frontmatter  # noqa: E402

__all__ = [
    "ALLOWED_PLUGIN_FIELDS",
    "FLAT_HOOK_EVENTS",
    "GROUPED_HOOK_EVENTS",
    "MAX_RULES_BYTES",
    "build_agent_markdown",
    "build_plugin",
    "parse_simple_yaml",
    "split_frontmatter",
    "strip_frontmatter",
    "validate_plugin",
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True, help="output plugin directory")
    ap.add_argument("--no-mcp", action="store_true", help="omit mcp_config.json from the plugin")
    ap.add_argument("--validate", action="store_true", help="validate generated plugin bundle")
    args = ap.parse_args()

    out = build_plugin(args.out, include_mcp=not args.no_mcp)
    if args.validate:
        errs = validate_plugin(out)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(1)
    print(f"built Antigravity plugin: {out}")


if __name__ == "__main__":
    main()
