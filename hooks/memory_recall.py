#!/usr/bin/env python3
"""Just-In-Time (JIT) memory recall hook for all 5 agents.

- Prompt mode (`--event prompt`): attached to Antigravity PreInvocation and Claude/Codex/Copilot/Cursor
  UserPromptSubmit / beforeSubmitPrompt / userPromptSubmitted. Injects 0..10 relevance-gated memories
  (adaptive compact bodies, deduplicated per conversation; configurable via `AGENTIC_JIT_MAX_MEMORIES`
  and `AGENTIC_JIT_MIN_SCORE`), emitting 0 tokens on non-matching turns.
- Error mode (`--event error`): attached to PostToolUseFailure (and Antigravity PreInvocation invocationNum > 1
  when the latest transcript tool step failed). Looks up up to 3 matching `pitfall` memories.
Always fails open (exit 0) so recall never blocks work.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

from _hook_io import atomic_write_json, is_temp_dir, read_stdin_json, state_path  # noqa: E402
from agentic.common import env_float as _env_float  # noqa: E402

_ERR_SIGNAL_RE = re.compile(
    r"(?:exited with code [1-9]|exit status [1-9]|Traceback \(most recent call last\)|"
    r"PermissionError|FileNotFoundError|ModuleNotFoundError|SyntaxError|DNSError|YAMLException|"
    r"fatal:|ERROR:|command not found|not recognized as)",
    re.I,
)
_MAX_CONVS = 150


def _short_hash(text: str) -> str:
    import hashlib

    return hashlib.sha256((text or "").encode("utf-8", errors="replace")).hexdigest()[:16]


def _load_dedup() -> tuple[Path, dict]:
    p = state_path("recall-dedup.json", "AGENTIC_RECALL_DEDUP_FILE", "agentic-recall-dedup.json")
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        return p, (data if isinstance(data, dict) else {})
    except Exception:
        return p, {}


def _save_dedup(path: Path, data: dict, conv_id: str, entry: dict) -> None:
    data[conv_id] = entry
    if len(data) > _MAX_CONVS:
        keys = list(data.keys())[-_MAX_CONVS:]
        data = {k: data[k] for k in keys}
    try:
        atomic_write_json(path, data, prefix=".rd-")
    except OSError:
        pass


def _extract_latest_transcript_error(transcript_path: str) -> str:
    if not transcript_path:
        return ""
    p = Path(transcript_path)
    if not p.is_file():
        return ""
    try:
        size = p.stat().st_size
        with p.open("rb") as f:
            if size > 32768:
                f.seek(size - 32768)
                f.readline()
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        typ = str(obj.get("type") or "")
        if typ == "USER_INPUT":
            return ""
        err = obj.get("error")
        if isinstance(err, str) and err.strip():
            return err.strip()[:800]
        if typ in ("TOOL_RESPONSE", "TOOL_RESULT") or obj.get("tool_response"):
            blob = json.dumps(obj, ensure_ascii=False)
            if _ERR_SIGNAL_RE.search(blob):
                return blob[:1200]
            return ""
    return ""


def _extract_prompt_text(ev: dict, target: str) -> str:
    if target == "agy":
        return str(ev.get("lastUserInput") or ev.get("prompt") or "").strip()
    return str(ev.get("prompt") or ev.get("lastUserInput") or ev.get("userPrompt") or "").strip()


def _extract_error_text(ev: dict) -> str:
    parts: list[str] = []
    for k in ("error", "tool_error", "stderr", "message"):
        v = ev.get(k)
        if isinstance(v, str) and v.strip():
            parts.append(v.strip()[:600])
    resp = ev.get("tool_response")
    if isinstance(resp, str) and resp.strip():
        parts.append(resp.strip()[:600])
    elif isinstance(resp, dict):
        for rk in ("stderr", "error", "output"):
            rv = resp.get(rk)
            if isinstance(rv, str) and rv.strip():
                parts.append(rv.strip()[:600])
    ti = ev.get("tool_input") if isinstance(ev.get("tool_input"), dict) else {}
    if not ti and isinstance(ev.get("toolArgs"), str):
        try:
            parsed = json.loads(ev["toolArgs"])
            if isinstance(parsed, dict):
                ti = parsed
        except ValueError:
            pass
    elif not ti and isinstance(ev.get("toolArgs"), dict):
        ti = ev["toolArgs"]
    cmd = str(ti.get("command") or ti.get("CommandLine") or "").strip()
    if cmd:
        parts.append(cmd[:300])
    return "\n".join(parts)


def _emit(target: str, event: str, block: str) -> None:
    if not block:
        if target in ("agy", "copilot", "cursor"):
            print("{}")
        return
    if target == "agy":
        print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": block}}]}))
    elif target in ("copilot", "cursor"):
        print(json.dumps({"additionalContext": block}))
    else:
        hook_name = "PostToolUseFailure" if event == "error" else "UserPromptSubmit"
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": hook_name,
                "additionalContext": block,
            }
        }))


def _env_int(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(lo, min(hi, int(raw)))
    except ValueError:
        return default


def _resolve_recall_hits(
    store: Path,
    ev: dict,
    target: str,
    event: str,
    cwd: str,
    seen_ids: set[str],
    last_prompt_h: str,
    last_err_h: str,
) -> tuple[list[dict], str, str, str, bool]:
    from agentic.memory.recall import (
        DEFAULT_ERROR_MIN_SCORE,
        DEFAULT_JIT_LIMIT,
        DEFAULT_MIN_SCORE,
        jit_recall,
    )

    max_mem = _env_int("AGENTIC_JIT_MAX_MEMORIES", DEFAULT_JIT_LIMIT, 1, DEFAULT_JIT_LIMIT)
    min_score = _env_float("AGENTIC_JIT_MIN_SCORE", DEFAULT_MIN_SCORE, 1.0, 50.0)
    err_limit = min(3, max_mem)
    err_min = min(min_score, DEFAULT_ERROR_MIN_SCORE)

    if event == "error":
        err_text = _extract_error_text(ev)
        err_h = _short_hash(err_text)
        if err_text and err_h != last_err_h:
            hits = jit_recall(store, err_text, cwd, exclude_ids=seen_ids, kinds=("pitfall",), limit=err_limit, min_score=err_min)
            return hits, "Known pitfall (JIT):", last_prompt_h, err_h, True
        return [], "Relevant memory (JIT):", last_prompt_h, last_err_h, False

    prompt_text = _extract_prompt_text(ev, target)
    if prompt_text.startswith("SYSTEM INSTRUCTIONS:"):
        return [], "", last_prompt_h, last_err_h, False
    prompt_h = _short_hash(prompt_text) if prompt_text else ""
    if prompt_text and prompt_h != last_prompt_h:
        hits = jit_recall(store, prompt_text, cwd, exclude_ids=seen_ids, limit=max_mem, min_score=min_score)
        return hits, "Relevant memory (JIT):", prompt_h, last_err_h, True
    if target == "agy" and int(ev.get("invocationNum") or 1) > 1:
        err_text = _extract_latest_transcript_error(str(ev.get("transcriptPath") or ""))
        err_h = _short_hash(err_text) if err_text else ""
        if err_text and err_h != last_err_h:
            hits = jit_recall(store, err_text, cwd, exclude_ids=seen_ids, kinds=("pitfall",), limit=err_limit, min_score=err_min)
            return hits, "Known pitfall (JIT):", last_prompt_h, err_h, True
    return [], "Relevant memory (JIT):", last_prompt_h, last_err_h, False


def _resolve_target_and_cwd(ev: dict, target_arg: str) -> tuple[str, str, str]:
    target = target_arg
    if target == "auto":
        target = "agy" if any(k in ev for k in ("conversationId", "invocationNum", "lastUserInput")) else "claude"
    cwd = str(ev.get("cwd") or (ev.get("workspacePaths") or [""])[0] or ev.get("workspacePath") or "")
    conv_id = str(ev.get("conversationId") or ev.get("session_id") or ev.get("transcriptPath") or ev.get("transcript_path") or "default")
    return target, cwd, conv_id


def _evaluate_usage_update(
    target: str,
    ev: dict,
    usage_enabled: bool,
    usage_tier: str,
    usage_min_pct: object,
    quota_stop_pct: object = None,
) -> tuple[str, str, object, object, bool]:
    if not usage_enabled:
        return "", usage_tier, usage_min_pct, quota_stop_pct, False
    guard_dirty = False
    next_stop_pct: object = quota_stop_pct
    try:
        from agentic.usage import evaluate_quota_guard, evaluate_usage_alert

        guard = evaluate_quota_guard(target, ev=ev, allow_bg_refresh=(target == "agy"))
        if guard is not None:
            if guard["triggered"]:
                cur_pct = float(guard["min_tripped_pct"])
                prev_stop = float(quota_stop_pct) if isinstance(quota_stop_pct, (int, float)) else None
                if prev_stop is None or cur_pct <= prev_stop - 2.0:
                    return guard["message"], usage_tier, usage_min_pct, cur_pct, True
                return "", usage_tier, usage_min_pct, quota_stop_pct, False
            if quota_stop_pct is not None:
                next_stop_pct = None
                guard_dirty = True
        alert = evaluate_usage_alert(target, ev=ev, allow_bg_refresh=(target == "agy"))
    except Exception:
        alert = None
    if not alert:
        return "", usage_tier, usage_min_pct, next_stop_pct, guard_dirty
    if alert["level"] == "ok" and usage_tier:
        return "", "", None, next_stop_pct, True
    if alert["level"] not in ("warn", "critical"):
        return "", usage_tier, usage_min_pct, next_stop_pct, guard_dirty
    prev_pct = float(usage_min_pct) if isinstance(usage_min_pct, (int, float)) else 101.0
    tier_changed = alert["level"] != usage_tier
    crit_drop = alert["level"] == "critical" and usage_tier == "critical" and alert["min_pct"] <= prev_pct - 5.0
    if tier_changed or crit_drop:
        return alert["message"], alert["level"], alert["min_pct"], next_stop_pct, True
    return "", usage_tier, usage_min_pct, next_stop_pct, guard_dirty


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Precision-gated JIT memory recall hook.")
    ap.add_argument("--target", choices=("auto", "agy", "claude", "codex", "copilot", "cursor"), default="auto")
    ap.add_argument("--event", choices=("prompt", "error"), default="prompt")
    args = ap.parse_args(argv)

    ev = read_stdin_json()
    target, cwd, conv_id = _resolve_target_and_cwd(ev, args.target)
    in_temp = is_temp_dir(cwd, empty_is_temp=False)
    recall_ok = os.environ.get("AGENTIC_DISABLE_JIT_RECALL") != "1" and (not in_temp or bool(os.environ.get("APPFORGE_MEMORY_DIR", "").strip()))
    store = None
    if recall_ok:
        from agentic.memory.paths import resolve_store

        cand = resolve_store(None)
        store = cand if cand.is_dir() else None
    usage_ok = args.event == "prompt" and (not in_temp or bool(os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip())) and not _extract_prompt_text(ev, target).startswith("SYSTEM INSTRUCTIONS:")
    if store is None and not usage_ok:
        _emit(target, args.event, "")
        return

    dedup_path, dedup_data = _load_dedup()
    conv_state = dedup_data.get(conv_id) if isinstance(dedup_data.get(conv_id), dict) else {}
    seen_ids = set(conv_state.get("ids") or [])
    last_prompt_h, last_err_h = str(conv_state.get("last_prompt") or ""), str(conv_state.get("last_err") or "")
    hits, header, dirty, recall_block = [], "", False, ""
    if store is not None:
        hits, header, last_prompt_h, last_err_h, dirty = _resolve_recall_hits(store, ev, target, args.event, cwd, seen_ids, last_prompt_h, last_err_h)
        if hits:
            from agentic.memory.recall import format_recall_block, record_recall_hits

            new_ids = [h["id"] for h in hits]
            seen_ids.update(new_ids)
            record_recall_hits(store, new_ids)
            recall_block = format_recall_block(hits, header=header)
            dirty = True

    usage_msg, usage_tier, usage_min_pct, quota_stop_pct, usage_dirty = _evaluate_usage_update(
        target,
        ev,
        usage_ok,
        str(conv_state.get("usage_tier") or ""),
        conv_state.get("usage_min_pct"),
        conv_state.get("quota_stop_pct"),
    )
    if dirty or usage_dirty:
        entry: dict = {"ids": sorted(seen_ids)[-200:], "last_prompt": last_prompt_h, "last_err": last_err_h}
        if usage_tier:
            entry.update({"usage_tier": usage_tier, "usage_min_pct": usage_min_pct})
        if quota_stop_pct is not None:
            entry["quota_stop_pct"] = quota_stop_pct
        if conv_state.get("quota_stop_pretool_pct") is not None and not (usage_dirty and quota_stop_pct is None):
            entry["quota_stop_pretool_pct"] = conv_state["quota_stop_pretool_pct"]
        _save_dedup(dedup_path, dedup_data, conv_id, entry)
    blocks = [b for b in (recall_block, usage_msg) if b]
    _emit(target, args.event, "\n\n".join(blocks))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        if any(t in sys.argv for t in ("agy", "copilot", "cursor")):
            print("{}")
    sys.exit(0)
