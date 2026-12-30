#!/usr/bin/env python3
"""PreCompact hook: prints concise preservation guidance plus active plan and uncommitted git files."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def git_out(cwd: str, *args: str, strip: bool = True) -> str:
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=3)
        if r.returncode != 0:
            return ""
        return r.stdout.strip() if strip else r.stdout.rstrip("\r\n")
    except Exception:
        return ""


def find_plan_files(cwd: str) -> list[str]:
    root = Path(cwd)
    found: list[str] = []
    for rel in ("PLAN.md", ".agentic-handoff.md", "HANDOFF.md", ".claude/HANDOFF.md", ".gemini/HANDOFF.md"):
        if (root / rel).is_file():
            found.append(rel)
    for pat in (".loop-state*.md", "loop-state*.md"):
        for p in sorted(root.glob(pat)):
            if p.is_file() and p.name not in found:
                found.append(p.name)
    tmp_dir = root / "tmp"
    if tmp_dir.is_dir():
        for p in sorted(tmp_dir.glob("loop-state*.md")):
            if p.is_file():
                found.append(f"tmp/{p.name}")
    return found[:5]


def detect_verify_hint(cwd: str) -> str:
    root = Path(cwd)
    cfg = root / ".agentic-verify.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            cmd = data.get("command")
            if isinstance(cmd, list) and cmd:
                return " ".join(str(x) for x in cmd)
            if isinstance(cmd, str) and cmd.strip():
                return cmd.strip()
        except Exception:
            pass
    for doc in ("AGENTS.md", "CLAUDE.md", "GEMINI.md"):
        p = root / doc
        if not p.is_file():
            continue
        try:
            for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
                if not re.search(r"(?i)\b(?:verify|test)\b", ln):
                    continue
                m = re.search(r"`([^`]+)`", ln)
                if m and len(m.group(1)) <= 120:
                    cand = m.group(1).strip()
                    if re.search(r"\b(?:pytest|test|npm|python|python3|cargo|go|pwsh)\b", cand):
                        return cand
        except OSError:
            pass
    return ""


def detect_scope_lock(cwd: str) -> str:
    env_scope = os.environ.get("AGENTIC_SCOPE_FILE", "").strip()
    if env_scope:
        sp = Path(os.path.expandvars(os.path.expanduser(env_scope)))
        if not sp.is_absolute():
            sp = Path(cwd) / sp
    else:
        sp = Path(cwd) / ".agentic-scope.json"
    if not sp.is_file():
        return ""
    try:
        cfg = json.loads(sp.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            return f"Active scope lock: {sp.name} (invalid JSON)"
        mode = "deny" if str(cfg.get("mode") or "ask").lower() == "deny" else "ask"
        raw_allowed = cfg.get("allowed_paths")
        paths = [str(p) for p in raw_allowed[:5] if isinstance(p, str)] if isinstance(raw_allowed, list) else []
        extra = f" (+{len(raw_allowed) - 5} more)" if isinstance(raw_allowed, list) and len(raw_allowed) > 5 else ""
        return f"Active scope lock ({sp.name}, mode={mode}): {', '.join(paths) or '(empty)'}{extra}"
    except (OSError, ValueError):
        return f"Active scope lock: {sp.name} (unreadable)"


def main() -> None:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
        d = json.loads(raw) if raw else {}
    except Exception:
        d = {}
    ws_paths = d.get("workspacePaths")
    first_ws = ws_paths[0] if isinstance(ws_paths, list) and ws_paths and isinstance(ws_paths[0], str) else ""
    cwd = d.get("cwd") or d.get("workspacePath") or first_ws or os.getcwd()

    lines = [
        "PreCompact checkpoint: preserve active plan/state path, exact verify command & last result, key decisions, constraints, and uncommitted files.",
    ]
    plans = find_plan_files(cwd)
    if plans:
        lines.append("Active plan/handoff files: " + ", ".join(plans))
    scope_hint = detect_scope_lock(cwd)
    if scope_hint:
        lines.append(scope_hint)
    verify_hint = detect_verify_hint(cwd)
    if verify_hint:
        lines.append(f"Verify command: `{verify_hint}`")
    branch = git_out(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    if branch:
        lines.append(f"Git branch: {branch}")
    status = git_out(cwd, "status", "--short", "-uall", strip=False)
    if status:
        dirty = status.splitlines()[:10]
        lines.append("Uncommitted files:")
        lines.extend(f"  {ln}" for ln in dirty)
        if len(status.splitlines()) > 10:
            lines.append(f"  (+{len(status.splitlines()) - 10} more)")
    print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
