#!/usr/bin/env python3
"""PreToolUse hook: blocks broken agy flags and legacy Gemini <=3 slugs; asks before LLM eval runs."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
from _hook_io import read_stdin_json  # noqa: E402

CMD_TOOLS = {"run_command", "Bash", "PowerShell"}
WRITE_TOOLS = {
    "write_file",
    "write_to_file",
    "edit_file",
    "replace_file_content",
    "multi_replace_file_content",
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
}

_AGY_MODE_DEFAULT_RE = re.compile(r"\bagy\b[^\n;&|]*--mode(?:=|\s+)[\"']?default\b")
_AGENT_MODE_DEFAULT_RE = re.compile(r'"agentMode"\s*:\s*"default"')
_AGY_LEGACY_MODEL_RE = re.compile(
    r"\bagy\b[^\n;&|]*--model(?:=|\s+)[\"']?(?:gemini-[123](?:\b|[-.])|gemini-(?:flash|pro)-latest\b)",
    re.I,
)
_LEGACY_SLUG_RE = re.compile(r"\b(?:gemini-3(?:\.\d+)?(?:-[a-z0-9.-]+)?|gemini-flash-latest|gemini-pro-latest)\b", re.I)
_AGY_CTX_RE = re.compile(r"\b(?:antigravity|agy)\b", re.I)
_UPGRADE_CTX_RE = re.compile(
    r"(?:legacy-slug-ok|resolve_model|LEGACY_MAP|LEGACY_GEMINI|UPGRADE_MAP|upgrade_model|deprecated|aliases?)",
    re.I,
)
_EVAL_CMD_RE = re.compile(
    r"(?:\bevals/run_eval\.py\b|\brun_eval\.py\b|\bpytest\b[^\n;&|]*-m\s+[\"']?llm\b"
    r"|\b(?:for|while)\b[^\n]*\b(?:claude|agy)\s+-p\b)"
)


def _emit(decision: str, reason: str, is_agy: bool) -> None:
    if is_agy:
        out = {"decision": decision}
        if reason:
            out["reason"] = f"agy-guard: {reason}"
        print(json.dumps(out))
    elif decision in ("deny", "ask"):
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": f"agy-guard: {reason}",
            }
        }))
    else:
        print("{}")
    sys.exit(0)


def _is_test_or_doc(path_str: str) -> bool:
    norm = path_str.replace("\\", "/").lower()
    name = Path(norm).name
    if Path(norm).suffix in (".md", ".txt", ".rst", ".log"):
        return True
    return "/tests/" in f"/{norm}" or name.startswith("test_") or "_test." in name or ".test." in name or ".spec." in name


def _extract_written_text(ti: dict) -> str:
    chunks: list[str] = []
    for k in ("content", "new_string", "new_source", "Content", "CodeContent", "Replacement", "ReplacementContent"):
        v = ti.get(k)
        if isinstance(v, str) and v:
            chunks.append(v)
    for k in ("edits", "ReplacementChunks"):
        v = ti.get(k)
        if isinstance(v, list):
            for item in v:
                if isinstance(item, dict):
                    for sk in ("new_string", "ReplacementContent", "Replacement"):
                        sv = item.get(sk)
                        if isinstance(sv, str) and sv:
                            chunks.append(sv)
    return "\n".join(chunks)


def _check_command(cmd: str) -> tuple[str, str] | None:
    if "agy-guard-ok" not in cmd and _AGY_MODE_DEFAULT_RE.search(cmd):
        return ("deny", "agy CLI rejects --mode default; valid values are accept-edits, auto, or plan.")
    if "legacy-slug-ok" not in cmd and _AGY_LEGACY_MODEL_RE.search(cmd):
        return ("deny", "legacy Gemini <=3 slug passed to agy; use Gemini 4 tiers (e.g. gemini-4-hydrogen-low / gemini-4-neon-high).")
    if os.environ.get("AGENTIC_ALLOW_LLM_EVAL") != "1" and _EVAL_CMD_RE.search(cmd):
        return (
            "ask",
            "LLM eval command detected — confirm run count & token budget before executing "
            "(set AGENTIC_ALLOW_LLM_EVAL=1 to bypass).",
        )
    return None


def _check_write(path_str: str, text: str) -> tuple[str, str] | None:
    if not text or _is_test_or_doc(path_str):
        return None
    if _AGENT_MODE_DEFAULT_RE.search(text):
        for line in text.splitlines():
            if _AGENT_MODE_DEFAULT_RE.search(line) and "agy-guard-ok" not in line:
                return ("deny", 'agy rejects "agentMode": "default"; omit it or use accept-edits, auto, or plan.')
    if (_AGY_CTX_RE.search(text) or _AGY_CTX_RE.search(path_str)) and _LEGACY_SLUG_RE.search(text):
        lines = text.splitlines()
        for idx, line in enumerate(lines):
            if not _LEGACY_SLUG_RE.search(line):
                continue
            window = "\n".join(lines[max(0, idx - 3) : min(len(lines), idx + 4)])
            if _UPGRADE_CTX_RE.search(window):
                continue
            if _AGY_CTX_RE.search(window) or _AGY_CTX_RE.search(path_str):
                return (
                    "deny",
                    "legacy Gemini <=3 slug in Antigravity provider code; use Gemini 4 tiers or mark upgrade mappings with # legacy-slug-ok.",
                )
    return None


_IS_AGY = False


def check_payload(tool: str, ti: dict, cwd: str = ".") -> tuple[str, str] | None:
    """Checks a normalized PreToolUse tool payload; returns ('deny'|'ask', reason) or None."""
    if tool in CMD_TOOLS:
        val = ti.get("CommandLine") if ti.get("CommandLine") is not None else ti.get("command")
        cmd = str(val) if val is not None else ""
        return _check_command(cmd)
    if tool in WRITE_TOOLS:
        path_str = str(
            ti.get("file_path")
            or ti.get("notebook_path")
            or ti.get("path")
            or ti.get("filePath")
            or ti.get("Path")
            or ti.get("AbsolutePath")
            or ti.get("TargetFile")
            or ""
        )
        return _check_write(path_str, _extract_written_text(ti))
    return None


def main() -> None:
    global _IS_AGY
    d = read_stdin_json()
    is_agy = "toolCall" in d
    _IS_AGY = is_agy
    if is_agy:
        tc = d.get("toolCall") or {}
        tool, ti = tc.get("name", ""), tc.get("args") or {}
    else:
        tool, ti = d.get("tool_name", ""), d.get("tool_input") or {}

    hit = check_payload(tool, ti)
    if hit:
        _emit(hit[0], hit[1], is_agy)
    _emit("allow", "", is_agy)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        print('{"decision":"allow"}' if _IS_AGY else "{}")
        sys.exit(0)
