#!/usr/bin/env python3
"""Zero-token terminal statusline for Claude Code: model, branch, true free context, and session rate limits."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile


def _is_temp_dir(path_str: str) -> bool:
    if not path_str:
        return False
    try:
        resolved = os.path.normcase(os.path.realpath(path_str))
        temp_root = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    except OSError:
        return False
    for prefix in (temp_root, "/tmp", "/private/tmp", "/var/folders", "/private/var/folders"):
        norm = prefix.rstrip("/\\")
        if resolved == norm or resolved.startswith(norm + os.sep):
            return True
    return False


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


def format_status(d: dict) -> str:
    parts: list[str] = []
    model = d.get("model")
    if isinstance(model, dict):
        raw_name = model.get("display_name") or model.get("id") or ""
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if name:
            parts.append(name.replace("$", ""))
    elif isinstance(model, str) and model.strip():
        parts.append(model.strip().replace("$", ""))

    ws = d.get("workspace") if isinstance(d.get("workspace"), dict) else {}
    cwd = ws.get("current_dir") or d.get("cwd") or ""
    branch = git_branch(str(cwd))
    if branch:
        parts.append(branch.replace("$", ""))

    cw = d.get("context_window") if isinstance(d.get("context_window"), dict) else {}
    rem = num(cw.get("remaining_percentage"))
    used = num(cw.get("used_percentage"))
    if rem is not None:
        parts.append(f"free {round(max(0.0, rem - 16.5))}%")
    elif used is not None:
        parts.append(f"free {round(max(0.0, (100.0 - used) - 16.5))}%")

    rl = d.get("rate_limits") if isinstance(d.get("rate_limits"), dict) else {}
    has_reset = any(isinstance(rl.get(k), dict) and rl[k].get("resets_at") is not None for k in ("five_hour", "seven_day"))
    explicit_cache = bool(os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip())
    if rl and (explicit_cache or (not _is_temp_dir(str(cwd)) and has_reset)):
        try:
            from pathlib import Path

            repo = str(Path(__file__).resolve().parent.parent)
            if repo not in sys.path:
                sys.path.insert(0, repo)
            from agentic.usage import record_claude_rate_limits

            record_claude_rate_limits(rl)
        except Exception:
            pass
    for key, label in (("five_hour", "5h"), ("seven_day", "7d")):
        bucket = rl.get(key)
        if isinstance(bucket, dict):
            pct = num(bucket.get("used_percentage"))
            if pct is not None:
                parts.append(f"{label} {round(max(0.0, pct))}%")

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
