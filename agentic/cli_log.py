"""CLI handler for `agentic-context log`: compact slicing for large text logs and JSONL transcripts."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def _read_lines(path: Path) -> list[str] | None:
    if not path.is_file():
        print(f"Error: log file not found: {path}", file=sys.stderr)
        return None
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _clip(text: str, max_chars: int) -> str:
    flat = text.replace("\r", "").replace("\n", " ")
    return flat if max_chars <= 0 or len(flat) <= max_chars else flat[:max_chars] + "..."


def _search_jsonl(lines: list[str], rx: re.Pattern[str], limit: int, max_chars: int) -> list[dict[str, object]]:
    hits: list[dict[str, object]] = []
    for idx, raw in enumerate(lines, 1):
        m = rx.search(raw)
        if not m:
            continue
        meta = ""
        try:
            obj = json.loads(raw)
            if isinstance(obj, dict):
                step = obj.get("step_index", obj.get("source", ""))
                typ = obj.get("type", "")
                meta = f"step={step} type={typ}" if step != "" or typ else ""
        except ValueError:
            pass
        start = max(0, m.start() - 60)
        end = min(len(raw), m.end() + max_chars)
        hits.append({"line": idx, "meta": meta, "text": _clip(raw[start:end], max_chars)})
        if len(hits) >= limit:
            break
    return hits


def _cmd_log_search(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser()
    lines = _read_lines(path)
    if lines is None:
        return 2
    flags = re.IGNORECASE if args.ignore_case else 0
    try:
        rx = re.compile(args.pattern, flags)
    except re.error as exc:
        print(f"Error: invalid regex {args.pattern!r}: {exc}", file=sys.stderr)
        return 2

    if path.suffix.lower() == ".jsonl":
        hits = _search_jsonl(lines, rx, max(1, args.limit), max(20, args.max_chars))
    else:
        hits = []
        ctx = max(0, args.context)
        for idx, raw in enumerate(lines):
            if not rx.search(raw):
                continue
            lo = max(0, idx - ctx)
            hi = min(len(lines), idx + ctx + 1)
            snippet = "\n".join(f"L{j + 1}: {_clip(lines[j], args.max_chars)}" for j in range(lo, hi))
            hits.append({"line": idx + 1, "meta": "", "text": snippet})
            if len(hits) >= max(1, args.limit):
                break

    if args.json:
        print(json.dumps({"file": str(path), "count": len(hits), "hits": hits}, indent=2))
        return 0
    if not hits:
        print("No matches.")
        return 0
    for h in hits:
        prefix = f"L{h['line']} ({h['meta']}): " if h["meta"] else f"L{h['line']}: "
        body = str(h["text"])
        print(body if body.startswith("L") and not h["meta"] else prefix + body)
    return 0


def _cmd_log_section(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser()
    lines = _read_lines(path)
    if lines is None:
        return 2
    start_idx = next((i for i, ln in enumerate(lines) if args.start in ln), -1)
    if start_idx == -1:
        print(f"Section marker not found: {args.start!r}", file=sys.stderr)
        return 1
    end_marker = args.end
    if end_marker is None and args.start.startswith("==> ["):
        end_marker = "<== ["
    max_lines = max(1, args.max_lines)
    out: list[str] = []
    for ln in lines[start_idx : start_idx + max_lines]:
        out.append(ln)
        if end_marker and len(out) > 1 and end_marker in ln:
            break
    print("\n".join(out))
    return 0


def _cmd_log_line(args: argparse.Namespace) -> int:
    path = Path(args.file).expanduser()
    lines = _read_lines(path)
    if lines is None:
        return 2
    idx = args.line_no - 1
    if not (0 <= idx < len(lines)):
        print(f"Error: line {args.line_no} out of range (1..{len(lines)})", file=sys.stderr)
        return 1
    raw = lines[idx]
    if args.field:
        try:
            obj = json.loads(raw)
        except ValueError as exc:
            print(f"Error: line {args.line_no} is not valid JSON: {exc}", file=sys.stderr)
            return 1
        val = obj.get(args.field) if isinstance(obj, dict) else None
        text = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False, indent=2)
        print(_clip(text, args.max_chars) if args.max_chars > 0 else text)
        return 0
    print(_clip(raw, args.max_chars) if args.max_chars > 0 else raw)
    return 0


def cmd_log(args: argparse.Namespace) -> int:
    """Implements `agentic-context log <search|section|line>`."""
    action = args.log_action
    if action == "search":
        return _cmd_log_search(args)
    if action == "section":
        return _cmd_log_section(args)
    if action == "line":
        return _cmd_log_line(args)
    print(f"Error: unknown log action {action!r}", file=sys.stderr)
    return 2
