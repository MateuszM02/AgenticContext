"""Cross-agent subscription quota cache, background refresh, and threshold-gated caution alerts."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from agentic.common import atomic_write_json as _atomic_write_json, env_float as _env_float, is_temp_dir as _is_temp_dir
from agentic.usage_guard import (
    DEFAULT_GUARD_SESSION_PCT,
    DEFAULT_GUARD_WEEKLY_PCT,
    GUARD_NEAR_TTL_S,
    _GUARD_MODES,
    _clamp_guard_pct,
    evaluate_quota_guard,
    load_quota_guard_config,
    save_quota_guard_config,
)
from agentic.usage_providers import (
    _3P_MODEL_RE,
    _CODEX_TAIL_BYTES,
    _active_buckets,
    _collect_newest_codex_rollouts,
    _fmt_reset,
    _format_summary,
    _parse_codex_tail,
    _parse_ts,
    _sorted_num_dirs,
    detect_agy_pool,
    parse_agy_usage_json,
    read_codex_rollout_usage,
)

__all__ = [
    "DEFAULT_CRIT_PCT",
    "DEFAULT_GUARD_SESSION_PCT",
    "DEFAULT_GUARD_WEEKLY_PCT",
    "DEFAULT_WARN_PCT",
    "GUARD_NEAR_TTL_S",
    "HEALTHY_TTL_S",
    "LOCK_TTL_S",
    "LOW_TTL_S",
    "_3P_MODEL_RE",
    "_CODEX_TAIL_BYTES",
    "_GUARD_MODES",
    "_acquire_lock",
    "_active_buckets",
    "_clamp_guard_pct",
    "_collect_newest_codex_rollouts",
    "_fmt_reset",
    "_format_summary",
    "_parse_codex_tail",
    "_parse_ts",
    "_save_provider",
    "_sorted_num_dirs",
    "detect_agy_pool",
    "evaluate_quota_guard",
    "evaluate_usage_alert",
    "get_provider_usage",
    "is_usage_disabled",
    "load_quota_guard_config",
    "parse_agy_usage_json",
    "read_codex_rollout_usage",
    "record_claude_rate_limits",
    "refresh_agy_usage",
    "save_quota_guard_config",
    "usage_cache_path",
]

DEFAULT_WARN_PCT = 25.0
DEFAULT_CRIT_PCT = 10.0
HEALTHY_TTL_S = 300
LOW_TTL_S = 120
LOCK_TTL_S = 30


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


def _safe_float(val: object, default: float = 0.0) -> float:
    try:
        num = float(val)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _get_codex_usage(
    home: Path | None,
    ts: float,
    cached: dict | None,
    read_only: bool,
    cache_file: Path | None,
) -> dict | None:
    live = read_codex_rollout_usage(home=home, now=ts)
    if live and (not cached or _safe_float(live.get("updated_at")) >= _safe_float(cached.get("updated_at"))):
        explicit_cache = cache_file is not None or bool(os.environ.get("AGENTIC_USAGE_CACHE_FILE", "").strip())
        if not read_only and (explicit_cache or not (home is not None and _is_temp_dir(str(home)))):
            _save_provider("codex", live, cache_file)
        return live
    return cached


def _agy_refresh_ttl(cached: dict | None, ts: float, home: Path | None) -> float:
    warn_pct = _env_float("AGENTIC_USAGE_WARN_PCT", DEFAULT_WARN_PCT, 1.0, 95.0)
    active = _active_buckets(list(cached.get("buckets") or []), ts, updated_at=cached.get("updated_at")) if cached else []
    is_low = any(b["remaining_pct"] <= warn_pct for b in active)
    ttl = LOW_TTL_S if is_low else HEALTHY_TTL_S
    guard_cfg = load_quota_guard_config(home=home)
    if guard_cfg["enabled"] and active:
        near_guard = any(
            (b["window"] == "weekly" and b["remaining_pct"] <= guard_cfg["weekly_pct"] + 5.0)
            or (b["window"] == "5h" and b["remaining_pct"] <= guard_cfg["session_pct"] + 5.0)
            for b in active
        )
        if near_guard:
            ttl = min(ttl, GUARD_NEAR_TTL_S)
    return ttl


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
        return _get_codex_usage(home, ts, cached, read_only, cache_file)
    if provider == "agy" and allow_bg_refresh and not read_only:
        age = ts - _safe_float(cached.get("updated_at")) if cached else float("inf")
        if not cached or age > _agy_refresh_ttl(cached, ts, home):
            refresh_agy_usage(sync=False, cache_file=cache_file)
    return cached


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
