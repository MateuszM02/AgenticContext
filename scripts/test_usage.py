#!/usr/bin/env python3
"""Regression tests for subscription usage provider readers, cache isolation, and hook wiring."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
HOOKS_DIR = REPO / "hooks"
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

from agentic import usage  # noqa: E402
import session_start  # noqa: E402


def test_parse_ts_normalizes_ms() -> None:
    now = 1_760_000_000.0
    assert abs((usage._parse_ts(now * 1000.0) or 0.0) - now) < 0.01
    assert abs((usage._parse_ts(now) or 0.0) - now) < 0.01


def test_spawn_bg_agy_refresh_passes_cache_file() -> None:
    with tempfile.TemporaryDirectory() as td:
        custom_cache = Path(td) / "custom-cache.json"
        captured: dict = {}

        def fake_popen(cmd, **kwargs):
            captured["cmd"] = cmd
            return None

        with mock.patch.object(usage.subprocess, "Popen", side_effect=fake_popen):
            usage._spawn_bg_agy_refresh(cache_file=custom_cache)
        code = captured["cmd"][3]
        assert repr(str(custom_cache)) in code, f"missing cache_file in bg code: {code}"
        assert "cache_file=Path(" in code


def test_parse_agy_3p_model_re() -> None:
    now = time.time()
    raw = {
        "command": {
            "data": {
                "groups": [
                    {"name": "Anthropic Opus", "buckets": [{"id": "b1", "window": "5h", "remaining_fraction": 0.05, "reset_time": now + 3600}]},
                    {"name": "Gemini", "buckets": [{"id": "gem_5h", "window": "5h", "remaining_fraction": 0.9, "reset_time": now + 3600}]},
                ]
            }
        }
    }
    snap = usage.parse_agy_usage_json(raw, now=now)
    assert snap is not None
    pools = {b["pool"]: b["remaining_pct"] for b in snap["buckets"]}
    assert pools == {"3p": 5.0, "gemini": 90.0}, pools
    assert usage.detect_agy_pool({"model": "anthropic_claude"}) == "3p"
    assert usage.detect_agy_pool({"model": "claude4"}) == "3p"
    assert usage.detect_agy_pool({"model": "gemini-neon"}) == "gemini"
    # Invalid updated_at must not raise
    assert len(usage._active_buckets([{"pool": "default", "window": "5h", "remaining_pct": 50.0, "resets_at": None}], now=now, updated_at="bad")) == 1
    # Lock acquisition failure must skip write (no clobber)
    with tempfile.TemporaryDirectory() as td:
        cache = Path(td) / "usage-cache.json"
        cache.write_text('{"agy": {"keep": true}}', encoding="utf-8")
        with mock.patch.object(usage, "_acquire_lock", return_value=None), mock.patch.object(usage.time, "sleep"):
            usage._save_provider("claude", {"overwrite": True}, cache_file=cache)
        assert json.loads(cache.read_text(encoding="utf-8")) == {"agy": {"keep": True}}


def test_codex_isolation_mtime_fallback_and_env() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake_xdg = tmp / "xdg"
        cx_dir = tmp / "codex_home"
        sess = cx_dir / "sessions" / "2026" / "12" / "28"
        sess.mkdir(parents=True)
        rollout = sess / "rollout-1.jsonl"
        old_mtime = time.time() - 7200
        row = {
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "rate_limits": {
                    "primary": {"used_percent": 30.0, "resets_at": time.time() + 3600},
                },
            },
        }
        rollout.write_text(json.dumps(row) + "\n", encoding="utf-8")
        os.utime(rollout, (old_mtime, old_mtime))

        # 1. Temp home must NOT persist into default XDG usage-cache.json
        fake_home = tmp / "home"
        fake_sess = fake_home / ".codex" / "sessions"
        fake_sess.mkdir(parents=True)
        fake_roll = fake_sess / "rollout-2.jsonl"
        fake_roll.write_text(json.dumps(row) + "\n", encoding="utf-8")
        os.utime(fake_roll, (old_mtime, old_mtime))
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(fake_xdg)}, clear=False):
            os.environ.pop("AGENTIC_USAGE_CACHE_FILE", None)
            snap = usage.get_provider_usage("codex", home=fake_home, allow_bg_refresh=False)
            assert snap is not None
            assert abs(snap["updated_at"] - old_mtime) < 2.0, f"expected mtime fallback, got {snap['updated_at']} vs {old_mtime}"
            assert not (fake_xdg / "agentic-context" / "usage-cache.json").exists(), "temp home polluted live cache"

        # 2. cmd_usage must honor CODEX_HOME when --home is omitted
        cache = tmp / "usage-cache.json"
        env = dict(os.environ, CODEX_HOME=str(cx_dir), AGENTIC_USAGE_CACHE_FILE=str(cache))
        r = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "usage", "--provider", "codex", "--json"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(r.stdout)
        assert data["codex"]["available"] is True
        assert data["codex"]["alert"]["min_pct"] == 70.0

        # 3. agy available=False when all buckets are expired
        expired_snap = {"provider": "agy", "updated_at": time.time() - 9000, "buckets": [{"pool": "gemini", "window": "5h", "remaining_pct": 10.0, "resets_at": time.time() - 60}]}
        usage._save_provider("agy", expired_snap, cache_file=cache)
        r_agy = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "usage", "--provider", "agy", "--json"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert json.loads(r_agy.stdout)["agy"]["available"] is False


def test_statusline_rejects_empty_cwd_and_expired_resets() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake_xdg = tmp / "xdg"
        env = dict(os.environ, XDG_STATE_HOME=str(fake_xdg))
        env.pop("AGENTIC_USAGE_CACHE_FILE", None)
        cache_path = fake_xdg / "agentic-context" / "usage-cache.json"

        # Empty cwd with future resets_at must NOT write live cache
        payload_empty_cwd = json.dumps({
            "cwd": "",
            "rate_limits": {"five_hour": {"used_percentage": 55, "resets_at": time.time() + 3600}},
        })
        subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "statusline.py")], input=payload_empty_cwd, env=env, text=True, check=True)
        assert not cache_path.exists(), "empty cwd statusline polluted live cache"

        # Expired resets_at even with explicit cache must NOT save
        explicit = tmp / "explicit.json"
        env_exp = dict(env, AGENTIC_USAGE_CACHE_FILE=str(explicit))
        payload_expired = json.dumps({
            "cwd": str(REPO),
            "rate_limits": {"five_hour": {"used_percentage": 80, "resets_at": time.time() - 60}},
        })
        subprocess.run([sys.executable, "-I", str(REPO / "scripts" / "statusline.py")], input=payload_expired, env=env_exp, text=True, check=True)
        assert not explicit.exists(), "expired statusline bucket should not be saved"


def test_session_start_skips_usage_in_temp_dir() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ)
        env.pop("AGENTIC_USAGE_CACHE_FILE", None)
        with mock.patch.dict(env, clear=False), mock.patch.dict(os.environ, env, clear=True):
            with mock.patch("agentic.usage.evaluate_usage_alert", side_effect=AssertionError("should not run")):
                assert session_start.usage_context_block("agy", {"workspacePath": td}, cwd=td) == ""

        # Standalone `python3 -I hooks/session_start.py` with XDG_STATE_HOME (no AGENTIC_USAGE_CACHE_FILE)
        xdg = Path(td) / "xdg"
        cache = xdg / "agentic-context" / "usage-cache.json"
        now = time.time()
        usage._save_provider(
            "claude",
            {"provider": "claude", "updated_at": now, "buckets": [{"pool": "default", "window": "5h", "remaining_pct": 8.0, "resets_at": now + 3600}]},
            cache_file=cache,
        )
        sub_env = dict(
            os.environ,
            XDG_STATE_HOME=str(xdg),
            AGENTIC_SETTINGS_FILE=str(Path(td) / "no-settings.json"),
            AGENTIC_DISABLE_AGENTS_HINT="1",
            AGENTIC_DISABLE_TOOLS_HINT="1",
        )
        sub_env.pop("AGENTIC_USAGE_CACHE_FILE", None)
        r = subprocess.run(
            [sys.executable, "-I", str(REPO / "hooks" / "session_start.py"), "--format", "claude"],
            input=json.dumps({"cwd": str(REPO)}),
            env=sub_env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert "Subscription quota critical" in r.stdout, f"missing alert under python3 -I: {r.stdout!r} {r.stderr!r}"


def test_memory_recall_usage_when_jit_disabled_and_tier_reset() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        cache = tmp / "usage-cache.json"
        dedup = tmp / "recall-dedup.json"
        now = time.time()
        low_snap = {"provider": "claude", "updated_at": now, "buckets": [{"pool": "default", "window": "5h", "remaining_pct": 15.0, "resets_at": now + 3600}]}
        usage._save_provider("claude", low_snap, cache_file=cache)
        env = dict(
            os.environ,
            AGENTIC_DISABLE_JIT_RECALL="1",
            AGENTIC_USAGE_CACHE_FILE=str(cache),
            AGENTIC_RECALL_DEDUP_FILE=str(dedup),
        )
        ev = json.dumps({"session_id": "s1", "cwd": str(REPO), "prompt": "hello"})

        # First call warns even though JIT recall is disabled
        r1 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "memory_recall.py"), "--target", "claude", "--event", "prompt"], input=ev, env=env, capture_output=True, text=True, check=True)
        assert "Subscription quota low" in r1.stdout, r1.stdout

        # Second call at same level deduplicates
        r2 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "memory_recall.py"), "--target", "claude", "--event", "prompt"], input=ev, env=env, capture_output=True, text=True, check=True)
        assert r2.stdout.strip() == "", r2.stdout

        # Quota recovers to ok -> resets usage_tier
        ok_snap = {"provider": "claude", "updated_at": now + 10, "buckets": [{"pool": "default", "window": "5h", "remaining_pct": 85.0, "resets_at": now + 3600}]}
        usage._save_provider("claude", ok_snap, cache_file=cache)
        r3 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "memory_recall.py"), "--target", "claude", "--event", "prompt"], input=ev, env=env, capture_output=True, text=True, check=True)
        assert r3.stdout.strip() == "", r3.stdout

        # Drops back to warn -> fires again!
        low_snap2 = {"provider": "claude", "updated_at": now + 20, "buckets": [{"pool": "default", "window": "5h", "remaining_pct": 18.0, "resets_at": now + 3600}]}
        usage._save_provider("claude", low_snap2, cache_file=cache)
        r4 = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "memory_recall.py"), "--target", "claude", "--event", "prompt"], input=ev, env=env, capture_output=True, text=True, check=True)
        assert "Subscription quota low" in r4.stdout, r4.stdout


def test_codex_newest_first_date_walk() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        now = time.time()
        older = home / ".codex" / "sessions" / "2026" / "11" / "01"
        newer = home / ".codex" / "sessions" / "2026" / "12" / "29"
        older.mkdir(parents=True)
        newer.mkdir(parents=True)
        old_row = {"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 90.0, "resets_at": now + 3600}}}}
        new_row = {"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 20.0, "resets_at": now + 3600}}}}
        (older / "rollout-old.jsonl").write_text(json.dumps(old_row) + "\n", encoding="utf-8")
        # Even if an older folder has a newer mtime, YYYY/MM/DD newest-first finds newer date first.
        (newer / "rollout-new.jsonl").write_text(json.dumps(new_row) + "\n", encoding="utf-8")
        (newer / "rollout-a.jsonl").write_text('{"type":"other"}\n', encoding="utf-8")
        (newer / "rollout-b.jsonl").write_text('{"type":"other"}\n', encoding="utf-8")
        os.utime(older / "rollout-old.jsonl", (now, now))
        os.utime(newer / "rollout-new.jsonl", (now - 100, now - 100))
        os.utime(newer / "rollout-a.jsonl", (now - 50, now - 50))
        os.utime(newer / "rollout-b.jsonl", (now - 40, now - 40))
        with mock.patch.object(Path, "rglob", side_effect=AssertionError("should not rglob YYYY/MM/DD sessions")):
            snap = usage.read_codex_rollout_usage(home=home, now=now)
        assert snap is not None and snap["buckets"][0]["remaining_pct"] == 80.0, snap


def test_get_provider_usage_read_only_no_side_effects() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        cache = tmp / "usage-cache.json"
        now = time.time()
        cx_sess = tmp / ".codex" / "sessions" / "2026" / "12" / "30"
        cx_sess.mkdir(parents=True)
        row = {"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 25.0, "resets_at": now + 3600}}}}
        (cx_sess / "rollout-ro.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        with mock.patch.object(usage, "_save_provider", side_effect=AssertionError("read_only must not save")):
            snap = usage.get_provider_usage("codex", home=tmp, read_only=True, cache_file=cache)
        assert snap is not None and snap["buckets"][0]["remaining_pct"] == 75.0
        assert not cache.exists()
        with mock.patch.object(usage, "refresh_agy_usage", side_effect=AssertionError("read_only must not refresh")):
            assert usage.get_provider_usage("agy", allow_bg_refresh=True, read_only=True, cache_file=cache) is None


def test_quota_guard_config_thresholds_and_hooks() -> None:
    import dispatch

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        settings = tmp / "settings.json"
        cache = tmp / "usage-cache.json"
        dedup = tmp / "recall-dedup.json"
        now = time.time()
        base_env = {
            **os.environ,
            "AGENTIC_SETTINGS_FILE": str(settings),
            "AGENTIC_USAGE_CACHE_FILE": str(cache),
            "AGENTIC_RECALL_DEDUP_FILE": str(dedup),
            "AGENTIC_DISABLE_JIT_RECALL": "1",
        }
        for k in ("AGENTIC_QUOTA_STOP", "AGENTIC_QUOTA_STOP_WEEKLY", "AGENTIC_QUOTA_STOP_SESSION", "AGENTIC_QUOTA_STOP_MODE", "AGENTIC_DISABLE_USAGE_HINT"):
            base_env.pop(k, None)

        def write_snap(prov: str, weekly: float, session: float, pool: str = "default") -> None:
            data = {
                prov: {
                    "provider": prov,
                    "updated_at": now,
                    "buckets": [
                        {"pool": pool, "window": "weekly", "remaining_pct": weekly, "resets_at": now + 86400},
                        {"pool": pool, "window": "5h", "remaining_pct": session, "resets_at": now + 3600},
                    ],
                }
            }
            cache.write_text(json.dumps(data), encoding="utf-8")

        with mock.patch.dict(os.environ, base_env, clear=True):
            # 1. Off by default: returns None even at 1%
            write_snap("agy", 1.0, 1.0, pool="gemini")
            assert usage.load_quota_guard_config()["enabled"] is False
            assert usage.evaluate_quota_guard("agy", allow_bg_refresh=False, now=now) is None

            # 2. Boundary (exact 7.0% and 15.0%) does NOT trip when enabled
            usage.save_quota_guard_config(enabled=True, weekly_pct=7.0, session_pct=15.0, mode="notify")
            write_snap("agy", 7.0, 15.0, pool="gemini")
            res_eq = usage.evaluate_quota_guard("agy", allow_bg_refresh=False, now=now)
            assert res_eq is not None and res_eq["triggered"] is False

            # 3. Independent weekly-only trip (6.9% < 7%, 5h healthy at 80%)
            write_snap("agy", 6.9, 80.0, pool="gemini")
            res_wk = usage.evaluate_quota_guard("agy", allow_bg_refresh=False, now=now)
            assert res_wk is not None and res_wk["triggered"] is True and "weekly 6.9% < 7%" in res_wk["message"]

            # 4. Independent session-only trip (14.9% < 15%, weekly healthy at 50%)
            write_snap("agy", 50.0, 14.9, pool="gemini")
            res_s = usage.evaluate_quota_guard("agy", allow_bg_refresh=False, now=now)
            assert res_s is not None and res_s["triggered"] is True and "5h 14.9% < 15%" in res_s["message"]

            # 5. session_start emits cutoff message
            ss_block = session_start.usage_context_block("agy", cwd=str(tmp), allow_bg_refresh=False, read_only=True)
            assert "QUOTA CUTOFF REACHED" in ss_block and "5h 14.9% < 15%" in ss_block

            # 6. memory_recall dedup, 2% drop re-alert, and recovery reset
            mr_cmd = [sys.executable, "-I", str(REPO / "hooks" / "memory_recall.py"), "--target", "agy", "--event", "prompt"]
            ev = json.dumps({"conversationId": "qg-1", "lastUserInput": "hi", "cwd": str(tmp)})
            r1 = subprocess.run(mr_cmd, input=ev, env=base_env, capture_output=True, text=True, check=True)
            assert "QUOTA CUTOFF REACHED" in r1.stdout, r1.stdout
            r2 = subprocess.run(mr_cmd, input=ev, env=base_env, capture_output=True, text=True, check=True)
            assert "QUOTA CUTOFF REACHED" not in r2.stdout, r2.stdout
            # 2% further drop re-alerts
            write_snap("agy", 50.0, 12.8, pool="gemini")
            r3 = subprocess.run(mr_cmd, input=ev, env=base_env, capture_output=True, text=True, check=True)
            assert "QUOTA CUTOFF REACHED" in r3.stdout and "12.8%" in r3.stdout, r3.stdout
            # Recover and trip again -> fires again
            write_snap("agy", 50.0, 40.0, pool="gemini")
            subprocess.run(mr_cmd, input=ev, env=base_env, capture_output=True, text=True, check=True)
            write_snap("agy", 50.0, 14.5, pool="gemini")
            r4 = subprocess.run(mr_cmd, input=ev, env=base_env, capture_output=True, text=True, check=True)
            assert "QUOTA CUTOFF REACHED" in r4.stdout, r4.stdout

            # 7. dispatch PreToolUse notify mode on Claude (one-shot on Bash, silent on Read)
            write_snap("claude", 5.0, 80.0)
            _, out_read = dispatch.evaluate_pretool(
                {"session_id": "cl-1", "tool_name": "Read", "tool_input": {"file_path": str(tmp / "a.txt")}, "cwd": str(tmp)},
                target="claude",
            )
            assert "QUOTA CUTOFF REACHED" not in out_read
            _, out_bash1 = dispatch.evaluate_pretool(
                {"session_id": "cl-1", "tool_name": "Bash", "tool_input": {"command": "echo ok"}, "cwd": str(tmp)},
                target="claude",
            )
            assert "additionalContext" in out_bash1 and "QUOTA CUTOFF REACHED" in out_bash1, out_bash1
            _, out_bash2 = dispatch.evaluate_pretool(
                {"session_id": "cl-1", "tool_name": "Bash", "tool_input": {"command": "echo ok"}, "cwd": str(tmp)},
                target="claude",
            )
            assert "QUOTA CUTOFF REACHED" not in out_bash2

            # 8. dispatch PreToolUse ask mode returns ask, deny still wins
            usage.save_quota_guard_config(enabled=True, weekly_pct=7.0, session_pct=15.0, mode="ask")
            _, out_ask = dispatch.evaluate_pretool(
                {"session_id": "cl-2", "tool_name": "Bash", "tool_input": {"command": "echo hi"}, "cwd": str(tmp)},
                target="claude",
            )
            parsed_ask = json.loads(out_ask)
            assert parsed_ask["hookSpecificOutput"]["permissionDecision"] == "ask"
            _, out_deny = dispatch.evaluate_pretool(
                {"session_id": "cl-2", "tool_name": "Bash", "tool_input": {"command": "git push --force origin main"}, "cwd": str(tmp)},
                target="claude",
            )
            parsed_deny = json.loads(out_deny)
            assert parsed_deny["hookSpecificOutput"]["permissionDecision"] == "deny"

        # 9. CLI roundtrip + negative out-of-range test
        cli = [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py")]
        cli_env = {**base_env}
        cli_env.pop("AGENTIC_SETTINGS_FILE", None)
        r_st0 = subprocess.run([*cli, "usage", "guard", "status", "--home", str(tmp), "--json"], env=cli_env, capture_output=True, text=True, check=True)
        assert json.loads(r_st0.stdout)["enabled"] is False
        r_en = subprocess.run([*cli, "usage", "guard", "enable", "--weekly", "7", "--session", "15", "--mode", "notify", "--home", str(tmp), "--json"], env=cli_env, capture_output=True, text=True, check=True)
        assert json.loads(r_en.stdout) == {"enabled": True, "weekly_pct": 7.0, "session_pct": 15.0, "mode": "notify"}
        r_bad = subprocess.run([*cli, "usage", "guard", "enable", "--weekly", "99", "--home", str(tmp)], env=cli_env, capture_output=True, text=True, check=False)
        assert r_bad.returncode == 2
        r_dis = subprocess.run([*cli, "usage", "guard", "disable", "--home", str(tmp), "--json"], env=cli_env, capture_output=True, text=True, check=True)
        assert json.loads(r_dis.stdout)["enabled"] is False

        # 10. Env overrides and invalid save_quota_guard_config inputs
        env_ov = {
            **base_env,
            "AGENTIC_QUOTA_STOP": "1",
            "AGENTIC_QUOTA_STOP_WEEKLY": "12",
            "AGENTIC_QUOTA_STOP_SESSION": "20",
            "AGENTIC_QUOTA_STOP_MODE": "ask",
        }
        with mock.patch.dict(os.environ, env_ov, clear=True):
            cfg_ov = usage.load_quota_guard_config(home=tmp)
            assert cfg_ov == {"enabled": True, "weekly_pct": 12.0, "session_pct": 20.0, "mode": "ask"}, cfg_ov
        with mock.patch.dict(os.environ, base_env, clear=True):
            for kwargs in (
                {"weekly_pct": True},
                {"weekly_pct": float("nan")},
                {"session_pct": 99.0},
                {"mode": "block"},
            ):
                try:
                    usage.save_quota_guard_config(**kwargs, home=tmp)
                    raise AssertionError(f"expected ValueError for {kwargs}")
                except ValueError:
                    pass


def test_get_provider_usage_corrupt_updated_at() -> None:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        cache = tmp / "usage-cache.json"
        now = time.time()
        cache.write_text(
            json.dumps({
                "agy": {"provider": "agy", "updated_at": "bad", "buckets": []},
                "codex": {"provider": "codex", "updated_at": "bad", "buckets": []},
            }),
            encoding="utf-8",
        )
        with mock.patch.object(usage, "refresh_agy_usage") as m_ref:
            snap_agy = usage.get_provider_usage("agy", home=tmp, allow_bg_refresh=True, now=now, cache_file=cache)
            assert snap_agy is not None
            m_ref.assert_called_once()
        fake_live = {"provider": "codex", "updated_at": now, "buckets": []}
        with mock.patch.object(usage, "read_codex_rollout_usage", return_value=fake_live):
            snap_cx = usage.get_provider_usage("codex", home=tmp, read_only=True, now=now, cache_file=cache)
            assert snap_cx == fake_live


def main() -> None:
    test_parse_ts_normalizes_ms()
    test_spawn_bg_agy_refresh_passes_cache_file()
    test_parse_agy_3p_model_re()
    test_codex_isolation_mtime_fallback_and_env()
    test_codex_newest_first_date_walk()
    test_get_provider_usage_read_only_no_side_effects()
    test_statusline_rejects_empty_cwd_and_expired_resets()
    test_session_start_skips_usage_in_temp_dir()
    test_memory_recall_usage_when_jit_disabled_and_tier_reset()
    test_quota_guard_config_thresholds_and_hooks()
    test_get_provider_usage_corrupt_updated_at()
    print("test_usage: ok (11 tests)")


if __name__ == "__main__":
    main()
