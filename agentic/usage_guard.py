"""Off-by-default per-window subscription quota guard config and evaluation."""
from __future__ import annotations

import math
import os
import time
from pathlib import Path

from agentic.common import env_float as _env_float
from agentic.usage_providers import _active_buckets, _format_summary, detect_agy_pool

DEFAULT_GUARD_WEEKLY_PCT = 7.0
DEFAULT_GUARD_SESSION_PCT = 15.0
GUARD_NEAR_TTL_S = 60
_GUARD_MODES = ("notify", "ask")


def _clamp_guard_pct(val: object, default: float) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return default
    if not math.isfinite(val):
        return default
    return max(0.1, min(95.0, float(val)))


def load_quota_guard_config(home: Path | None = None) -> dict:
    """Loads off-by-default per-window quota guard settings with env overrides."""
    from agentic.extensions.picker import load_user_settings

    settings = load_user_settings(home)
    raw = settings.get("quota_guard") if isinstance(settings.get("quota_guard"), dict) else {}
    enabled = bool(raw.get("enabled", False))
    weekly_pct = _clamp_guard_pct(raw.get("weekly_pct"), DEFAULT_GUARD_WEEKLY_PCT)
    session_pct = _clamp_guard_pct(raw.get("session_pct"), DEFAULT_GUARD_SESSION_PCT)
    mode = str(raw.get("mode") or "notify").strip().lower()
    if mode not in _GUARD_MODES:
        mode = "notify"

    env_en = os.environ.get("AGENTIC_QUOTA_STOP", "").strip().lower()
    if env_en in ("1", "true", "yes", "on"):
        enabled = True
    elif env_en in ("0", "false", "no", "off"):
        enabled = False
    if os.environ.get("AGENTIC_QUOTA_STOP_WEEKLY", "").strip():
        weekly_pct = _env_float("AGENTIC_QUOTA_STOP_WEEKLY", weekly_pct, 0.1, 95.0)
    if os.environ.get("AGENTIC_QUOTA_STOP_SESSION", "").strip():
        session_pct = _env_float("AGENTIC_QUOTA_STOP_SESSION", session_pct, 0.1, 95.0)
    env_mode = os.environ.get("AGENTIC_QUOTA_STOP_MODE", "").strip().lower()
    if env_mode in _GUARD_MODES:
        mode = env_mode

    return {
        "enabled": enabled,
        "weekly_pct": round(weekly_pct, 2),
        "session_pct": round(session_pct, 2),
        "mode": mode,
    }


def _validate_pct(label: str, val: float) -> float:
    if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val) or not (0.1 <= float(val) <= 95.0):
        raise ValueError(f"{label} threshold must be between 0.1 and 95.0, got {val!r}")
    return round(float(val), 2)


def save_quota_guard_config(
    *,
    enabled: bool | None = None,
    weekly_pct: float | None = None,
    session_pct: float | None = None,
    mode: str | None = None,
    home: Path | None = None,
) -> dict:
    """Persists quota guard configuration into settings.json."""
    from agentic.extensions.picker import load_user_settings, save_user_settings

    settings = load_user_settings(home)
    raw = settings.get("quota_guard") if isinstance(settings.get("quota_guard"), dict) else {}
    merged = {
        "enabled": bool(raw.get("enabled", False)),
        "weekly_pct": _clamp_guard_pct(raw.get("weekly_pct"), DEFAULT_GUARD_WEEKLY_PCT),
        "session_pct": _clamp_guard_pct(raw.get("session_pct"), DEFAULT_GUARD_SESSION_PCT),
        "mode": str(raw.get("mode") or "notify").strip().lower(),
    }
    if merged["mode"] not in _GUARD_MODES:
        merged["mode"] = "notify"
    if enabled is not None:
        merged["enabled"] = bool(enabled)
    if weekly_pct is not None:
        merged["weekly_pct"] = _validate_pct("weekly", weekly_pct)
    if session_pct is not None:
        merged["session_pct"] = _validate_pct("session", session_pct)
    if mode is not None:
        norm_mode = str(mode).strip().lower()
        if norm_mode not in _GUARD_MODES:
            raise ValueError(f"mode must be 'notify' or 'ask', got {mode!r}")
        merged["mode"] = norm_mode
    save_user_settings({"quota_guard": merged}, home=home)
    return merged


def evaluate_quota_guard(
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
    config: dict | None = None,
) -> dict | None:
    """Evaluates off-by-default per-window quota cutoff (weekly < weekly_pct or 5h < session_pct)."""
    from agentic import usage as _u

    if _u.is_usage_disabled():
        return None
    cfg = config if isinstance(config, dict) else load_quota_guard_config(home=home)
    if not cfg.get("enabled"):
        return None
    ts = time.time() if now is None else float(now)
    if snap is None:
        snap = _u.get_provider_usage(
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

    weekly_lim = float(cfg["weekly_pct"])
    session_lim = float(cfg["session_pct"])
    tripped: list[dict] = []
    for b in buckets:
        if b["window"] == "weekly" and b["remaining_pct"] < weekly_lim:
            tripped.append({"window": "weekly", "remaining_pct": b["remaining_pct"], "threshold_pct": weekly_lim})
        elif b["window"] == "5h" and b["remaining_pct"] < session_lim:
            tripped.append({"window": "5h", "remaining_pct": b["remaining_pct"], "threshold_pct": session_lim})

    summary = _format_summary(buckets, ts, prefix_pool=(provider == "agy" and pool == "3p"))
    triggered = bool(tripped)
    min_tripped = min(t["remaining_pct"] for t in tripped) if tripped else None
    msg = ""
    if triggered:
        parts = ", ".join(f"{t['window']} {t['remaining_pct']:g}% < {t['threshold_pct']:g}%" for t in tripped)
        msg = (
            f"QUOTA CUTOFF REACHED ({parts} | {summary}): "
            "finish the current atomic step only, do not start new waves/tasks, and report what remains."
        )
    return {
        "triggered": triggered,
        "mode": str(cfg.get("mode") or "notify"),
        "provider": provider,
        "pool": pool,
        "min_tripped_pct": min_tripped,
        "tripped": tripped,
        "summary": summary,
        "message": msg,
        "config": cfg,
    }
