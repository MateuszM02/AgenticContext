"""Pure subscription quota parsers and Codex rollout readers for agentic.usage."""
from __future__ import annotations

import datetime
import json
import math
import os
import re
import time
from pathlib import Path

_CODEX_TAIL_BYTES = 65536
_3P_MODEL_RE = re.compile(r"(?:^|[^a-z])(claude|opus|sonnet|haiku|gpt|codex|o[134])(?=$|[^a-z])", re.I)


def _parse_ts(val: object) -> float | None:
    if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
        fval = float(val)
        return fval / 1000.0 if fval > 1e12 else fval
    if isinstance(val, str) and val.strip():
        s = val.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def _fmt_reset(resets_at: float | None, now: float) -> str:
    if resets_at is None:
        return ""
    rem = int(resets_at - now)
    if rem <= 0:
        return ""
    mins = rem // 60
    if mins < 60:
        return f"{max(1, mins)}m"
    hours, rem_m = divmod(mins, 60)
    if hours < 24:
        return f"{hours}h{rem_m}m" if rem_m else f"{hours}h"
    days, rem_h = divmod(hours, 24)
    return f"{days}d{rem_h}h" if rem_h else f"{days}d"


def _active_buckets(buckets: list[dict], now: float, updated_at: object = None) -> list[dict]:
    upd_ts = _parse_ts(updated_at)
    out: list[dict] = []
    for b in buckets:
        if not isinstance(b, dict):
            continue
        pct = b.get("remaining_pct")
        if not isinstance(pct, (int, float)) or isinstance(pct, bool) or not math.isfinite(pct):
            continue
        win = str(b.get("window") or "5h")
        rt = _parse_ts(b.get("resets_at"))
        if rt is not None and rt <= now:
            continue
        if rt is None and upd_ts is not None:
            max_age = (7 * 86400) if win == "weekly" else (5 * 3600)
            if now - upd_ts > max_age:
                continue
        out.append({
            "pool": str(b.get("pool") or "default"),
            "window": win,
            "remaining_pct": round(max(0.0, min(100.0, float(pct))), 1),
            "resets_at": rt,
        })
    return out


def detect_agy_pool(ev: dict | None) -> str:
    """Infers active Antigravity quota pool ('3p' or 'gemini') from hook event metadata."""
    if not isinstance(ev, dict):
        return "gemini"
    sources: list[dict] = [ev]
    for nested_k in ("settings", "metadata"):
        if isinstance(ev.get(nested_k), dict):
            sources.append(ev[nested_k])
    for src in sources:
        for k in ("model", "modelName", "model_name", "modelId", "model_id"):
            val = src.get(k)
            if isinstance(val, dict):
                val = val.get("id") or val.get("name") or val.get("display_name")
            if isinstance(val, str) and val.strip() and _3P_MODEL_RE.search(val):
                return "3p"
    return "gemini"


def parse_agy_usage_json(raw: dict, now: float | None = None) -> dict | None:
    """Normalizes `agy usage --json` output into provider snapshot format."""
    if not isinstance(raw, dict):
        return None
    ts = time.time() if now is None else float(now)
    groups = raw.get("command", {}).get("data", {}).get("groups", []) if isinstance(raw.get("command"), dict) else []
    buckets: list[dict] = []
    for grp in groups if isinstance(groups, list) else ():
        if not isinstance(grp, dict):
            continue
        gname = str(grp.get("name") or "").lower()
        for b in grp.get("buckets") or ():
            if not isinstance(b, dict):
                continue
            bid = str(b.get("id") or "").lower()
            if bid.startswith("3p") or _3P_MODEL_RE.search(gname) or _3P_MODEL_RE.search(bid):
                pool = "3p"
            else:
                pool = "gemini"
            frac = b.get("remaining_fraction")
            if not isinstance(frac, (int, float)) or isinstance(frac, bool) or not math.isfinite(frac):
                continue
            win = str(b.get("window") or ("weekly" if "weekly" in bid else "5h"))
            buckets.append({
                "pool": pool,
                "window": win,
                "remaining_pct": round(max(0.0, min(100.0, float(frac) * 100.0)), 1),
                "resets_at": _parse_ts(b.get("reset_time")),
            })
    return {"provider": "agy", "updated_at": ts, "buckets": buckets} if buckets else None


def _parse_codex_tail(path: Path, fallback_ts: float) -> dict | None:
    try:
        size = path.stat().st_size
        with path.open("rb") as f:
            if size > _CODEX_TAIL_BYTES:
                f.seek(size - _CODEX_TAIL_BYTES)
                f.readline()
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(raw.splitlines()):
        line = line.strip()
        if not line or '"token_count"' not in line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") != "event_msg":
            continue
        payload = obj.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "token_count":
            continue
        rl = payload.get("rate_limits")
        if not isinstance(rl, dict):
            continue
        buckets: list[dict] = []
        for key, win in (("primary", "5h"), ("secondary", "weekly")):
            b = rl.get(key)
            if not isinstance(b, dict):
                continue
            used = b.get("used_percent")
            if not isinstance(used, (int, float)) or isinstance(used, bool) or not math.isfinite(used):
                continue
            buckets.append({
                "pool": "default",
                "window": win,
                "remaining_pct": round(max(0.0, min(100.0, 100.0 - float(used))), 1),
                "resets_at": _parse_ts(b.get("resets_at")),
            })
        if buckets:
            ts = _parse_ts(obj.get("timestamp")) or fallback_ts
            return {"provider": "codex", "updated_at": ts, "buckets": buckets}
    return None


def _sorted_num_dirs(parent: Path, width: int) -> list[Path]:
    try:
        dirs = [p for p in parent.iterdir() if p.is_dir() and len(p.name) == width and p.name.isdigit()]
    except OSError:
        return []
    dirs.sort(key=lambda p: p.name, reverse=True)
    return dirs


def _collect_newest_codex_rollouts(sessions_dir: Path, limit: int = 3) -> list[tuple[float, Path]]:
    candidates: list[tuple[float, Path]] = []
    try:
        for p in sessions_dir.glob("rollout-*.jsonl"):
            try:
                candidates.append((p.stat().st_mtime, p))
            except OSError:
                continue
    except OSError:
        return []
    saw_date_dir = False
    for ydir in _sorted_num_dirs(sessions_dir, 4):
        saw_date_dir = True
        for mdir in _sorted_num_dirs(ydir, 2):
            for ddir in _sorted_num_dirs(mdir, 2):
                day_files: list[tuple[float, Path]] = []
                try:
                    for p in ddir.glob("rollout-*.jsonl"):
                        try:
                            day_files.append((p.stat().st_mtime, p))
                        except OSError:
                            continue
                except OSError:
                    continue
                if day_files:
                    day_files.sort(key=lambda item: item[0], reverse=True)
                    candidates.extend(day_files[:limit])
                    if len(candidates) >= limit:
                        break
            if len(candidates) >= limit:
                break
        if len(candidates) >= limit:
            break
    if not candidates and saw_date_dir:
        return []
    if not candidates:
        try:
            for p in sessions_dir.rglob("rollout-*.jsonl"):
                try:
                    candidates.append((p.stat().st_mtime, p))
                except OSError:
                    continue
        except OSError:
            return []
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[:limit]


def read_codex_rollout_usage(home: Path | None = None, now: float | None = None) -> dict | None:
    """Reads the latest non-null rate_limits from Codex rollout-*.jsonl logs."""
    codex_home = Path(os.environ["CODEX_HOME"]) if os.environ.get("CODEX_HOME", "").strip() and home is None else (home or Path.home()) / ".codex"
    sessions_dir = codex_home / "sessions"
    if not sessions_dir.is_dir():
        return None
    for mtime, fp in _collect_newest_codex_rollouts(sessions_dir, limit=3):
        snap = _parse_codex_tail(fp, mtime)
        if snap:
            return snap
    return None


def _format_summary(buckets: list[dict], now: float, prefix_pool: bool = False) -> str:
    parts: list[str] = []
    for b in buckets:
        reset_s = _fmt_reset(b.get("resets_at"), now)
        label = f"{b['pool']} {b['window']}" if prefix_pool and b["pool"] != "default" else b["window"]
        pct_i = round(b["remaining_pct"])
        parts.append(f"{label}: {pct_i}% left (resets in {reset_s})" if reset_s else f"{label}: {pct_i}% left")
    return ", ".join(parts)
