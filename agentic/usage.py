"""Cross-agent subscription quota cache, provider readers, and threshold-gated caution alerts."""
from __future__ import annotations

import datetime
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from agentic.common import atomic_write_json as _atomic_write_json, env_float as _env_float, is_temp_dir as _is_temp_dir

DEFAULT_WARN_PCT = 25.0
DEFAULT_CRIT_PCT = 10.0
HEALTHY_TTL_S = 300
LOW_TTL_S = 120
LOCK_TTL_S = 30
_CODEX_TAIL_BYTES = 65536
_3P_MODEL_RE = re.compile(r"(?:^|[^a-z])(claude|opus|sonnet|haiku|gpt|codex|o[134])(?=$|[^a-z])", re.I)


def is_usage_disabled() -> bool:
    """Returns True when AGENTIC_DISABLE_USAGE_HINT=1."""
    return os.environ.get("AGENTIC_DISABLE_USAGE_HINT") == "1"


def usage_cache_path() -> Path:
    """Returns the shared JSON cache path for subscription quota snapshots."""
    override = os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip()
    if override:
        return Path(override)
    state_root = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local" / "state")) / "agentic-context"
    try:
        state_root.mkdir(parents=True, exist_ok=True)
        return state_root / "usage-cache.json"
    except OSError:
        return Path(tempfile.gettempdir()) / "agentic-usage-cache.json"


def _load_cache(cache_file: Path | None = None) -> tuple[Path, dict]:
    path = cache_file or usage_cache_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        return path, (data if isinstance(data, dict) else {})
    except (OSError, ValueError):
        return path, {}


def _acquire_lock(lock_path: Path, ttl_s: float) -> int | None:
    now = time.time()
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    for _ in range(2):
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, str(int(now)).encode("ascii"))
            return fd
        except FileExistsError:
            try:
                if (now - lock_path.stat().st_mtime) >= ttl_s:
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                continue
            return None
        except OSError:
            return None
    return None


def _save_provider(provider: str, snap: dict, cache_file: Path | None = None) -> None:
    path = cache_file or usage_cache_path()
    lock = path.with_suffix(".wlock")
    fd: int | None = None
    for _ in range(25):
        fd = _acquire_lock(lock, 5.0)
        if fd is not None:
            break
        time.sleep(0.02)
    if fd is None:
        return
    try:
        _, data = _load_cache(path)
        data[provider] = snap
        try:
            _atomic_write_json(path, data, prefix=".uc-")
        except OSError:
            pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            lock.unlink(missing_ok=True)
        except OSError:
            pass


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


def record_claude_rate_limits(
    rate_limits: dict,
    now: float | None = None,
    cache_file: Path | None = None,
) -> dict | None:
    """Records Claude Code `statusLine` rate_limits into usage-cache.json."""
    if not isinstance(rate_limits, dict):
        return None
    ts = time.time() if now is None else float(now)
    buckets: list[dict] = []
    for key, win in (("five_hour", "5h"), ("seven_day", "weekly")):
        bucket = rate_limits.get(key)
        if not isinstance(bucket, dict):
            continue
        used = bucket.get("used_percentage")
        if not isinstance(used, (int, float)) or isinstance(used, bool) or not math.isfinite(used):
            continue
        rt = _parse_ts(bucket.get("resets_at"))
        if rt is not None and rt <= ts:
            continue
        buckets.append({
            "pool": "default",
            "window": win,
            "remaining_pct": round(max(0.0, min(100.0, 100.0 - float(used))), 1),
            "resets_at": rt,
        })
    if not buckets:
        return None
    snap = {"provider": "claude", "updated_at": ts, "buckets": buckets}
    _save_provider("claude", snap, cache_file)
    return snap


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


def _spawn_bg_agy_refresh(cache_file: Path | None = None) -> None:
    path = cache_file or usage_cache_path()
    lock = path.with_suffix(".lock")
    fd = _acquire_lock(lock, LOCK_TTL_S)
    if fd is None:
        return
    try:
        os.close(fd)
    except OSError:
        pass
    repo = str(Path(__file__).resolve().parent.parent)
    code = (
        f"import sys; from pathlib import Path; sys.path.insert(0, {repo!r}); "
        f"from agentic.usage import refresh_agy_usage; "
        f"refresh_agy_usage(sync=True, cache_file=Path({str(path)!r}))"
    )
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = 0x08000000 | 0x00000008  # CREATE_NO_WINDOW | DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen([sys.executable, "-I", "-c", code], **kwargs)
    except OSError:
        pass


def refresh_agy_usage(sync: bool = False, cache_file: Path | None = None, timeout: int = 12) -> dict | None:
    """Refreshes Antigravity quota via `agy usage --json` (sync or detached background)."""
    agy_exe = shutil.which("agy")
    if not agy_exe:
        return None
    if not sync:
        _spawn_bg_agy_refresh(cache_file)
        return None
    try:
        res = subprocess.run([agy_exe, "usage", "--json"], capture_output=True, text=True, timeout=timeout, check=False)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        parsed = json.loads(res.stdout)
        snap = parse_agy_usage_json(parsed)
        if snap:
            _save_provider("agy", snap, cache_file)
        return snap
    except Exception:
        return None


def get_provider_usage(
    provider: str,
    *,
    home: Path | None = None,
    allow_bg_refresh: bool = True,
    read_only: bool = False,
    now: float | None = None,
    cache_file: Path | None = None,
) -> dict | None:
    """Returns normalized quota snapshot for `provider` (agy/claude/codex/cursor/copilot)."""
    ts = time.time() if now is None else float(now)
    _, data = _load_cache(cache_file)
    cached = data.get(provider) if isinstance(data.get(provider), dict) else None

    if provider == "codex":
        live = read_codex_rollout_usage(home=home, now=ts)
        if live and (not cached or float(live.get("updated_at") or 0) >= float(cached.get("updated_at") or 0)):
            explicit_cache = cache_file is not None or bool(os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip())
            if not read_only and (explicit_cache or not (home is not None and _is_temp_dir(str(home)))):
                _save_provider("codex", live, cache_file)
            return live
        return cached
    if provider == "agy":
        if allow_bg_refresh and not read_only:
            warn_pct = _env_float("AGENTIC_USAGE_WARN_PCT", DEFAULT_WARN_PCT, 1.0, 95.0)
            age = ts - float(cached.get("updated_at") or 0) if cached else float("inf")
            active = _active_buckets(list(cached.get("buckets") or []), ts, updated_at=cached.get("updated_at")) if cached else []
            is_low = any(b["remaining_pct"] <= warn_pct for b in active)
            if not cached or age > (LOW_TTL_S if is_low else HEALTHY_TTL_S):
                refresh_agy_usage(sync=False, cache_file=cache_file)
        return cached
    return cached


def _format_summary(buckets: list[dict], now: float, prefix_pool: bool = False) -> str:
    parts: list[str] = []
    for b in buckets:
        reset_s = _fmt_reset(b.get("resets_at"), now)
        label = f"{b['pool']} {b['window']}" if prefix_pool and b["pool"] != "default" else b["window"]
        pct_i = round(b["remaining_pct"])
        parts.append(f"{label}: {pct_i}% left (resets in {reset_s})" if reset_s else f"{label}: {pct_i}% left")
    return ", ".join(parts)


def evaluate_usage_alert(
    provider: str,
    *,
    active_pool: str | None = None,
    ev: dict | None = None,
    home: Path | None = None,
    allow_bg_refresh: bool = True,
    read_only: bool = False,
    now: float | None = None,
    cache_file: Path | None = None,
    snap: dict | None = None,
) -> dict | None:
    """Evaluates quota threshold for the active provider/pool and builds a compact caution directive."""
    if is_usage_disabled():
        return None
    ts = time.time() if now is None else float(now)
    if snap is None:
        snap = get_provider_usage(
            provider,
            home=home,
            allow_bg_refresh=allow_bg_refresh,
            read_only=read_only,
            now=ts,
            cache_file=cache_file,
        )
    if not snap:
        return None
    buckets = _active_buckets(list(snap.get("buckets") or []), ts, updated_at=snap.get("updated_at"))
    pool = "default"
    if provider == "agy":
        pool = active_pool or detect_agy_pool(ev)
        buckets = [b for b in buckets if b["pool"] == pool]
    if not buckets:
        return None

    min_pct = min(b["remaining_pct"] for b in buckets)
    warn_pct = _env_float("AGENTIC_USAGE_WARN_PCT", DEFAULT_WARN_PCT, 1.0, 95.0)
    crit_pct = _env_float("AGENTIC_USAGE_CRIT_PCT", DEFAULT_CRIT_PCT, 1.0, warn_pct)
    level = "critical" if min_pct <= crit_pct else "warn" if min_pct <= warn_pct else "ok"
    summary = _format_summary(buckets, ts, prefix_pool=(provider == "agy" and pool == "3p"))
    if level == "critical":
        msg = (
            f"Subscription quota critical ({summary}): strict minimal-token mode — "
            "make only requested edits, avoid subagent fan-outs and broad searches, and ask before long multi-step work."
        )
    elif level == "warn":
        msg = (
            f"Subscription quota low ({summary}): conserve tokens — batch tool calls, "
            "prefer targeted grep/slices over full file reads, delegate mechanical work to Haiku/Flash-Lite, "
            "and skip speculative refactors."
        )
    else:
        msg = f"Subscription quota ({summary})."
    return {
        "provider": provider,
        "pool": pool,
        "level": level,
        "min_pct": min_pct,
        "summary": summary,
        "message": msg,
        "buckets": buckets,
        "updated_at": snap.get("updated_at"),
    }


if __name__ == "__main__":
    if "--refresh-agy" in sys.argv:
        refresh_agy_usage(sync=True)
    sys.exit(0)
