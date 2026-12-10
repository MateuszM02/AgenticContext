"""Quiet-wrapper and RTK command rewriting for noisy shell commands."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys

from agentic import REPO

# Only commands the RTK hook (`rtk hook claude`) leaves alone; it compresses npm run, tsc, pytest, git, grep and more.
NOISY = re.compile(r"^(npm (test|ci|install)|node (--test|scripts/smoke\.mjs)|py( -\d+)? -m pytest)\b")
QUIET = (REPO / "hooks" / "quiet.py").as_posix()


def quiet_rewrite_cmd(cmd: str, is_agy: bool) -> str | None:
    """Wraps a known noisy command (optionally after `cd <dir> &&`) through hooks/quiet.py."""
    if is_agy and os.name == "nt":
        return None
    m = re.match(r"^(cd\s+\S+\s*&&\s*)?(.+)$", cmd.strip(), re.S)
    if not m:
        return None
    prefix, rest = m.group(1) or "", m.group(2)
    if "# raw" in cmd or re.search(r"[|<>;&\n]|\$\(|`", rest) or not NOISY.match(rest):
        return None
    py = shlex.quote(sys.executable.replace("\\", "/"))
    return f"{prefix}{py} -I {shlex.quote(QUIET)} {shlex.quote(rest)}"


def rtk_rewrite_cmd(cmd: str, is_agy: bool) -> str | None:
    """Rewrites Antigravity POSIX shell commands through `rtk rewrite` when quiet.py did not handle them."""
    if not is_agy or os.name == "nt" or os.environ.get("AGENTIC_DISABLE_RTK") == "1":
        return None
    stripped = (cmd or "").strip()
    if not stripped or "# raw" in stripped or stripped.startswith("rtk "):
        return None
    rtk_bin = shutil.which("rtk")
    if not rtk_bin:
        return None
    try:
        r = subprocess.run([rtk_bin, "rewrite", stripped], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3)
    except Exception:
        return None
    # rtk >= 1.2 exits 3 when no allow-rule matches while still printing the rewritten command
    if r.returncode not in (0, 3):
        return None
    rewritten = r.stdout.strip()
    if not rewritten or rewritten == stripped:
        return None
    return rewritten
