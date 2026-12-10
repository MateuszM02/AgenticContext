#!/usr/bin/env python3
"""Checks or syncs chat/preferences.md against .rulesync/rules/global.md."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_GLOBAL = REPO / ".rulesync" / "rules" / "global.md"
DEFAULT_OUT = REPO / "chat" / "preferences.md"


def extract_light_models(global_text: str) -> tuple[str, str]:
    haiku = "Haiku"
    flash = "Gemini Flash"
    for line in global_text.splitlines():
        if line.lstrip().startswith("- Haiku") or "Gemini Flash" in line:
            if "Gemini Flash" in line:
                flash = "Gemini Flash"
            if "Haiku" in line:
                haiku = "Haiku"
            break
    return haiku, flash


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
        "For code: keep changes compact, ask unclear questions before starting, read current docs rather than guessing an API, and say what was verified and what was not.",
        "",
        "Report token usage only, never dollar estimates.",
        "",
        f"Say once, without repeating: if a task is simple, that {haiku} or {flash} may suffice; and when I ask for a correction, that editing my last message saves tokens.",
    ]
    return "\n".join(lines) + "\n"


def is_in_sync(out_path: Path = DEFAULT_OUT, global_md_path: Path = DEFAULT_GLOBAL) -> bool:
    if not out_path.is_file() or not global_md_path.is_file():
        return False
    expected = render_chat_preferences(global_md_path)
    actual = out_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    return actual == expected


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--check", action="store_true", help="exit 1 if chat preferences drifted from global.md")
    grp.add_argument("--write", action="store_true", help="write synced chat preferences from global.md")
    ap.add_argument("--global-md", type=Path, default=DEFAULT_GLOBAL)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    expected = render_chat_preferences(args.global_md)
    if args.write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(expected.encode("utf-8"))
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
