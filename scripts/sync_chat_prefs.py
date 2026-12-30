#!/usr/bin/env python3
"""Checks or syncs chat/preferences.md against .rulesync/rules/global.md."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.common import write_lf  # noqa: E402

DEFAULT_GLOBAL = REPO / ".rulesync" / "rules" / "global.md"
DEFAULT_OUT = REPO / "chat" / "preferences.md"


def extract_light_models(global_text: str) -> tuple[str, str]:
    in_routing = False
    for line in global_text.splitlines():
        s = line.strip()
        if s.startswith("## "):
            in_routing = s.lower() == "## model routing"
            continue
        if in_routing and s.startswith("- ") and ":" in s and "/" in s:
            head = s[2:].split(":", 1)[0]
            left, right = [p.strip() for p in head.split("/", 1)]
            if left and right:
                norm_right = "Gemini Flash" if right == "Gemini Flash-Lite or Flash" else right
                return left, norm_right
    raise ValueError("global.md missing '## Model routing' bullet with '<light-claude> / <light-gemini>: ...'")


def render_chat_preferences(global_md_path: Path = DEFAULT_GLOBAL) -> str:
    txt = global_md_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    required = (
        ("direct answers", "global.md missing direct answers preference"),
        ("compact", "global.md missing compact code rule"),
        ("Official docs", "global.md missing official docs rule"),
        ("token usage only", "global.md missing token-only reporting rule"),
    )
    lower = txt.lower()
    for needle, err in required:
        if needle.lower() not in lower:
            raise ValueError(err)

    haiku, flash = extract_light_models(txt)

    lines = [
        "Answer directly: no preamble, filler, affirmations or trailing summaries. Use plain prose or tight lists, and no decorative headers on short replies.",
        "",
        "For code: keep changes compact, ask unclear questions before starting, read current docs, run <cli> --help, and check live manifests rather than guessing APIs or flags, and say what was verified and what was not.",
        "",
        "Report token usage only, never dollar estimates.",
        "",
        f"Say once, without repeating: if a task is simple, that {haiku} or {flash} may suffice; and when I ask for a correction, that editing my last message saves tokens.",
    ]
    return "\n".join(lines) + "\n"


def is_in_sync(out_path: Path = DEFAULT_OUT, global_md_path: Path = DEFAULT_GLOBAL) -> bool:
    if not out_path.is_file() or not global_md_path.is_file():
        return False
    try:
        expected = render_chat_preferences(global_md_path)
        actual = out_path.read_text(encoding="utf-8").replace("\r\n", "\n")
        return actual == expected
    except (ValueError, OSError):
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--check", action="store_true", help="exit 1 if chat preferences drifted from global.md")
    grp.add_argument("--write", action="store_true", help="write synced chat preferences from global.md")
    ap.add_argument("--global-md", type=Path, default=DEFAULT_GLOBAL)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    try:
        expected = render_chat_preferences(args.global_md)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.write:
        write_lf(args.out, expected)
        print(f"synced {args.out}")
        return 0

    if not args.out.is_file():
        print(f"drift: missing {args.out}", file=sys.stderr)
        return 1
    actual = args.out.read_text(encoding="utf-8").replace("\r\n", "\n")
    if actual != expected:
        print(f"drift: {args.out} differs from {args.global_md}; run sync_chat_prefs.py --write", file=sys.stderr)
        return 1
    print(f"in sync: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
