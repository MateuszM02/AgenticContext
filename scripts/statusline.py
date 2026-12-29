#!/usr/bin/env python3
"""Zero-token terminal statusline for Claude Code: model, branch, true free context, and session rate limits."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

_REPO = str(Path(__file__).resolve().parent.parent)
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

from agentic.common import is_temp_dir  # noqa: E402


def git_branch(cwd: str) -> str:
    if not cwd or not os.path.isdir(cwd):
        return ""
    try:
        r = subprocess.run(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def num(val):
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        return float(val)
    return None


def _format_model(d: dict) -> str:
    model = d.get("model")
    if isinstance(model, dict):
        raw_name = model.get("display_name") or model.get("id") or ""
        return raw_name.strip().replace("$", "") if isinstance(raw_name, str) and raw_name.strip() else ""
    if isinstance(model, str) and model.strip():
        return model.strip().replace("$", "")
    return ""


def _format_context(d: dict) -> str:
    cw = d.get("context_window") if isinstance(d.get("context_window"), dict) else {}
    rem = num(cw.get("remaining_percentage"))
    used = num(cw.get("used_percentage"))
    if rem is not None:
        return f"free {round(max(0.0, rem - 16.5))}%"
    if used is not None:
        return f"free {round(max(0.0, (100.0 - used) - 16.5))}%"
    return ""


def _format_rate_limits(d: dict, cwd: str) -> list[str]:
    rl = d.get("rate_limits") if isinstance(d.get("rate_limits"), dict) else {}
    explicit_cache = bool(os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip())
    if rl and (explicit_cache or not is_temp_dir(cwd, empty_is_temp=True)):
        try:
            from agentic.usage import _parse_ts, record_claude_rate_limits

            now = time.time()
            has_future = any(
                isinstance(rl.get(k), dict) and (rt := _parse_ts(rl[k].get("resets_at"))) is not None and rt > now
                for k in ("five_hour", "seven_day")
            )
            if explicit_cache or has_future:
                record_claude_rate_limits(rl, now=now)
        except Exception:
            pass
    out: list[str] = []
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        bucket = rl.get(key)
        if isinstance(bucket, dict):
            pct = num(bucket.get("used_percentage"))
            if pct is not None:
                out.append(f"{label} {round(min(100.0, max(0.0, pct)))}%")
    return out


def format_status(d: dict) -> str:
    """Formats Claude Code statusline JSON into a compact single-line summary."""
    ws = d.get("workspace") if isinstance(d.get("workspace"), dict) else {}
    cwd = str(ws.get("current_dir") or d.get("cwd") or "")
    parts = [p for p in (_format_model(d), git_branch(cwd).replace("$", ""), _format_context(d)) if p]
    parts.extend(_format_rate_limits(d, cwd))
    return " | ".join(parts)


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        d = json.loads(raw) if raw else {}
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    line = format_status(d)
    if line:
        print(line)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
