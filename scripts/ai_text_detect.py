#!/usr/bin/env python3
"""Offline bilingual (EN/PL) AI-writing stylometry detector CLI.

Usage: ai-text-detect [FILE] [--json] [--lang auto|en|pl]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.ai_text import analyze_text  # noqa: E402


def _format_human(res: dict) -> str:
    lines = [
        f"Score: {res['score']}/100 ({res['verdict']}, confidence={res['confidence']}, lang={res['language']})",
        f"Stats: {res['word_count']} words, {res['sentence_count']} sentences, "
        f"burstiness_cv={res['metrics']['burstiness_cv']}, mattr={res['metrics']['mattr']}, "
        f"comp={res['metrics']['compression_ratio']}",
    ]
    if res["signals"]:
        lines.append("Signals:")
        for sig in res["signals"]:
            sign = "+" if sig["points"] > 0 else ""
            matches = ", ".join(sig["matches"][:4])
            lines.append(f"  [{sign}{sig['points']}] {sig['id']}: {matches}")
    if res["caveats"]:
        lines.append("Caveats: " + " | ".join(res["caveats"]))
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="ai-text-detect",
        description="Offline EN/PL stylometric AI-writing detector (zero network, zero paid APIs).",
    )
    ap.add_argument("file", nargs="?", help="Optional path to a UTF-8 text file (reads stdin if omitted).")
    ap.add_argument("--json", action="store_true", help="Emit JSON output.")
    ap.add_argument("--lang", choices=("auto", "en", "pl"), default="auto", help="Force language or auto-detect.")
    args = ap.parse_args()

    if args.file:
        path = Path(args.file)
        if not path.is_file():
            print(f"ai-text-detect: file not found: {path}", file=sys.stderr)
            return 2
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"ai-text-detect: failed to read {path}: {e}", file=sys.stderr)
            return 2
    else:
        text = sys.stdin.buffer.read().decode("utf-8", errors="replace")

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    result = analyze_text(text, lang=args.lang)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(_format_human(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
