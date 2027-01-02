#!/usr/bin/env python3
"""Wave 4 tests for doctor_checks, budget, common, usage/providers, tools_mgr, memory, and yaml_frontmatter."""
from __future__ import annotations

import datetime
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

from agentic import budget, common, doctor_checks, tools_mgr, usage, usage_providers, yaml_frontmatter
from agentic.memory import audit as mem_audit, lock as mem_lock, paths as mem_paths, recall as mem_recall, sync as mem_sync


def _make_mem(path: Path, mid: str, title: str, body: str, **meta_extra) -> None:
    meta = {
        "id": mid,
        "created": "2026-01-01T00:00:00.000Z",
        "last_retrieved": "2026-01-02T00:00:00.000Z",
        "retrieval_count": 0,
        "strength": 0.8,
        "pinned": False,
        "tags": ["alpha"],
    }
    meta.update(meta_extra)
    common.write_lf(path, yaml_frontmatter.dump_memory_md(meta, title, body))


def test_doctor_checks() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        repo = root / "repo"
        (repo / ".rulesync" / "rules").mkdir(parents=True)
        (repo / ".rulesync" / "rules" / "global.md").write_text("x" * 6001, encoding="utf-8")
        (repo / ".rulesync" / "rules" / "machine.md").write_text("\n".join(["ln"] * 17), encoding="utf-8")
        sk = repo / ".rulesync" / "skills" / "bad-sk"
        sk.mkdir(parents=True)
        (sk / "SKILL.md").write_text("---\nname: bad-sk\n---\nbody\n", encoding="utf-8")
        ag = repo / ".rulesync" / "subagents"
        ag.mkdir(parents=True)
        (ag / "a.md").write_text(f"---\ndescription: {'d' * 305}\n---\n", encoding="utf-8")
        with mock.patch.object(doctor_checks, "REPO", repo):
            rb = doctor_checks.check_rule_budgets()
        assert rb["status"] == "fail" and "global.md" in rb["detail"] and "machine.md" in rb["detail"]
        assert "bad-sk" in rb["detail"] and "missing name" in rb["detail"] and "305" in rb["detail"]

        assert doctor_checks.check_json_configs(home)["status"] == "warn"
        cfg = home / ".claude" / "settings.json"
        cfg.parent.mkdir(parents=True)
        cfg.write_text("[1, 2]", encoding="utf-8")
        assert "top-level" in doctor_checks.check_json_configs(home)["detail"]
        cfg.write_text("{bad", encoding="utf-8")
        assert doctor_checks.check_json_configs(home)["status"] == "fail"
        cfg.write_text('{"ok": true, // comment\n}', encoding="utf-8")
        assert doctor_checks.check_json_configs(home)["status"] == "ok"

        with mock.patch.object(doctor_checks, "tomllib", None):
            assert doctor_checks._validate_toml_text("[bad header") is not None
            assert doctor_checks._validate_toml_text("justtext") is not None
            assert doctor_checks._validate_toml_text('k = "bad\\q"') is not None
            assert doctor_checks._validate_toml_text('[ok]\nk = "v\\n"\n') is None

        mcpls = home / ".config" / "mcpls" / "mcpls.toml"
        mcpls.parent.mkdir(parents=True)
        mcpls.write_text('command = "definitely-missing-mcpls-bin-xyz"\n', encoding="utf-8")
        cm = doctor_checks.check_codex_and_mcpls(home, custom_home=False)
        assert cm["status"] == "warn" and "mcpls command missing" in cm["detail"]

        vpy = home / ".local" / "share" / "agentic-context" / "web-research-venv" / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        vpy.parent.mkdir(parents=True)
        vpy.write_text("#!/bin/sh\n", encoding="utf-8")
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1)):
            wr = doctor_checks.check_web_research_and_skills(home, repo=repo, custom_home=True)
        assert wr["status"] == "fail"
        with mock.patch.object(subprocess, "run", side_effect=OSError("boom")):
            assert doctor_checks.check_web_research_and_skills(home, repo=repo, custom_home=True)["status"] == "fail"

        cache_dir = repo / ".rulesync" / "skills" / "bad-sk" / "__pycache__"
        cache_dir.mkdir()
        wr2 = doctor_checks.check_web_research_and_skills(root / "empty", repo=repo, custom_home=False)
        assert wr2["status"] == "warn" and "__pycache__" in wr2["detail"]
        with mock.patch.object(doctor_checks, "REPO", repo):
            fixed = doctor_checks.auto_fix(root / "empty", True, [
                {"name": "chat_preferences", "status": "ok"},
                {"name": "json_configs", "status": "ok"},
                wr2,
            ])
        assert any("__pycache__" in f for f in fixed) and not cache_dir.exists()
        fake_scp = mock.Mock(DEFAULT_OUT=root / "prefs.md", render_chat_preferences=lambda: "ok\n")
        with mock.patch.object(doctor_checks, "_load_sync_chat_prefs", return_value=fake_scp):
            fixed2 = doctor_checks.auto_fix(root / "empty", True, [
                {"name": "chat_preferences", "status": "warn"},
                {"name": "json_configs", "status": "ok"},
            ])
        assert any("chat/preferences.md" in f for f in fixed2) and (root / "prefs.md").is_file()


def test_budget() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        home = root / "home"
        cdir = home / ".cursor" / "rules"
        cdir.mkdir(parents=True)
        (cdir / "global.mdc").write_text("hello", encoding="utf-8")
        (cdir / "extra.md").write_text("world!", encoding="utf-8")
        assert budget._read_rules_chars(home, budget._AGENT_PATHS["cursor"]) == 11

        s1 = home / "s1" / "alpha"
        s2 = home / "s2" / "alpha"
        s1.mkdir(parents=True)
        s2.mkdir(parents=True)
        (s1 / "SKILL.md").write_text("---\nname: alpha\ndescription: first\n---\nbody\n", encoding="utf-8")
        (s2 / "SKILL.md").write_text("---\nname: alpha\ndescription: dup\n---\nbody\n", encoding="utf-8")
        assert budget._skills_meta_chars([home / "s1", home / "s2"])[0] == 1

        ad = home / "agents"
        ad.mkdir()
        (ad / "a.toml").write_text('name = "one"\ndescription = "desc"\n', encoding="utf-8")
        (ad / "b.md").write_text("---\nname: two\ndescription: d2\n---\n", encoding="utf-8")
        assert budget._agents_meta_chars([ad], "*.toml")[0] == 1
        assert budget._agents_meta_chars([ad], "*.md")[0] == 1

        codex_toml = home / ".codex" / "config.toml"
        codex_toml.parent.mkdir(parents=True)
        codex_toml.write_text("[mcp_servers.a]\n[mcp_servers.b]\n", encoding="utf-8")
        assert budget._count_mcp_servers(home, budget._AGENT_PATHS["codex"]) == 2
        cj = home / ".claude.json"
        cj.write_text("{bad json", encoding="utf-8")
        assert budget._count_mcp_servers(home, budget._AGENT_PATHS["claude"]) == 0
        with mock.patch.object(Path, "is_file", side_effect=OSError("nope")):
            assert budget._count_mcp_servers(home, budget._AGENT_PATHS["claude"]) is None

        ss = root / "session_start.py"
        ss.write_text("pass\n", encoding="utf-8")
        agy_out = json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": "abcd"}}]}).encode("utf-8")
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=agy_out)):
            assert budget._session_start_subproc(ss, "agy", root, None) == 4
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=b"12345")):
            assert budget._session_start_subproc(ss, "claude", root, None) == 5
        with mock.patch.object(subprocess, "run", side_effect=OSError("fail")):
            assert budget._session_start_subproc(ss, "claude", root, None) == 0
            assert budget._session_start_chars(root, "claude", root, home=home) == 0
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0)):
            assert budget._median_ms(["echo"], b"", runs=2) >= 0.0

        txt = budget.format_budget({
            "home": str(home),
            "threshold_static_tokens": 100,
            "warnings": ["claude: too big"],
            "bench_ms": {"dispatch_agy_ms": 12.3},
            "agents": {
                "claude": {
                    "rules_tokens": 10, "machine_tokens": 2, "session_start_tokens": 5,
                    "skills_count": 1, "skills_meta_tokens": 3, "agents_count": 1, "agents_meta_tokens": 4,
                    "mcp_servers": None, "mcp_est_tokens": 0, "static_tokens": 24, "total_est_tokens": 24,
                    "status": "warn",
                },
            },
        })
        assert "?/??" in txt and "!" in txt and "dispatch_agy_ms" in txt and "[WARN]" in txt


def test_common() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        f = root / "file.txt"
        f.write_text("old", encoding="utf-8")
        if os.name == "posix":
            os.chmod(f, 0o640)
        common.write_lf(f, "a\r\nb\n")
        assert f.read_bytes() == b"a\nb\n"
        if os.name == "posix":
            assert (f.stat().st_mode & 0o777) == 0o640

        with mock.patch.object(os, "replace", side_effect=RuntimeError("boom")):
            try:
                common.write_lf(f, "x")
                raise AssertionError("expected RuntimeError")
            except RuntimeError:
                pass
        assert list(root.glob("*.tmp-*")) == []

        jf = root / "data.json"
        common.atomic_write_json(jf, {"a": 1})
        assert json.loads(jf.read_text(encoding="utf-8")) == {"a": 1}
        with mock.patch.object(os, "replace", side_effect=OSError("fail")):
            try:
                common.atomic_write_json(jf, {"a": 2}, prefix=".bad-")
                raise AssertionError("expected OSError")
            except OSError:
                pass
        assert list(root.glob(".bad-*")) == []

        db = root / "hippo.db"
        assert common.quarantine_sqlite_db(db) is None
        db.write_bytes(b"bad")
        Path(f"{db}-wal").write_bytes(b"w")
        q = common.quarantine_sqlite_db(db)
        assert q is not None and not db.exists() and Path(f"{q}-wal").is_file()

        with mock.patch.dict(os.environ, {"HOME": "", "USERPROFILE": ""}):
            with mock.patch.object(Path, "home", side_effect=RuntimeError("no home")):
                assert common.safe_home(fallback_cwd=False) is None
                assert common.safe_home(fallback_cwd=True) == Path.cwd()
        assert common.is_real_user_home(root) is False

        with mock.patch.dict(os.environ, {"ENV_F": "nan"}):
            assert common.env_float("ENV_F", 7.0, 1.0, 10.0) == 7.0
        with mock.patch.dict(os.environ, {"ENV_F": "999"}):
            assert common.env_float("ENV_F", 7.0, 1.0, 10.0) == 10.0

        mf = root / "rc.txt"
        common.upsert_managed_block(mf, "export A=1")
        assert common.BLOCK_START in mf.read_text(encoding="utf-8")
        assert common.strip_managed_block(mf) is True
        assert common.strip_managed_block(mf) is False

        with mock.patch("shutil.which", side_effect=lambda n: r"C:\Windows\System32\bash.exe" if n == "bash" else None):
            with mock.patch.object(common, "safe_is_file", return_value=False):
                assert common.find_bash(is_win=True) is None


def test_usage_and_providers() -> None:
    now = 1_700_000_000.0
    assert usage_providers._parse_ts(True) is None
    assert usage_providers._parse_ts(now * 1000) == now
    assert usage_providers._parse_ts("2026-01-01T00:00:00Z") is not None
    assert usage_providers._parse_ts("2026-01-01T00:00:00") is not None
    assert usage_providers._parse_ts("not-a-ts") is None
    assert usage_providers._fmt_reset(now - 10, now) == ""
    assert usage_providers._fmt_reset(now + 120, now) == "2m"
    assert usage_providers._fmt_reset(now + 7200, now) == "2h"
    assert usage_providers._fmt_reset(now + 172800, now) == "2d"

    active = usage_providers._active_buckets(
        [
            {"window": "5h", "remaining_pct": 120, "resets_at": None},
            {"window": "5h", "remaining_pct": 10, "resets_at": now - 5},
            {"window": "5h", "remaining_pct": 20, "resets_at": None},
            "bad",
        ],
        now,
        updated_at=now - 100,
    )
    assert active[0]["remaining_pct"] == 100.0 and len(active) == 2
    assert usage_providers.detect_agy_pool({"metadata": {"model": {"name": "claude-sonnet"}}}) == "3p"
    assert usage_providers.detect_agy_pool({"model": "gemini-pro"}) == "gemini"

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        sdir = root / ".codex" / "sessions"
        ddir = sdir / "2026" / "12" / "01"
        ddir.mkdir(parents=True)
        empty_sdir = root / "empty_sessions"
        (empty_sdir / "2026" / "01").mkdir(parents=True)
        assert usage_providers._collect_newest_codex_rollouts(empty_sdir) == []

        roll = ddir / "rollout-1.jsonl"
        ev_line = json.dumps({
            "type": "event_msg",
            "timestamp": "2026-12-01T10:00:00Z",
            "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 30}, "secondary": {"used_percent": 10}}},
        })
        roll.write_text(("x" * 70000) + "\n{bad\n" + ev_line + "\n", encoding="utf-8")
        snap = usage_providers.read_codex_rollout_usage(home=root)
        assert snap is not None and snap["buckets"][0]["remaining_pct"] == 70.0

        cf = root / "cache.json"
        with mock.patch("shutil.which", return_value=None):
            assert usage.refresh_agy_usage(sync=True, cache_file=cf) is None
        raw_agy = json.dumps({"command": {"data": {"groups": [{"name": "Gemini", "buckets": [{"id": "g-5h", "window": "5h", "remaining_fraction": 0.05}]}]}}})
        with mock.patch("shutil.which", return_value="/bin/agy"):
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1, stdout="")):
                assert usage.refresh_agy_usage(sync=True, cache_file=cf) is None
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout=raw_agy)):
                got = usage.refresh_agy_usage(sync=True, cache_file=cf)
        assert got is not None and got["buckets"][0]["remaining_pct"] == 5.0

        lk = root / "u.lock"
        fd = usage._acquire_lock(lk, 60.0)
        assert fd is not None
        os.close(fd)
        assert usage._acquire_lock(lk, 60.0) is None
        old = time.time() - 120
        os.utime(lk, (old, old))
        fd2 = usage._acquire_lock(lk, 60.0)
        assert fd2 is not None
        os.close(fd2)

        alert = usage.evaluate_usage_alert("agy", active_pool="gemini", snap=got, now=got["updated_at"])
        assert alert is not None and alert["level"] == "critical"
        with mock.patch.dict(os.environ, {"AGENTIC_DISABLE_USAGE_HINT": "1"}):
            assert usage.evaluate_usage_alert("agy", snap=got) is None


def test_tools_mgr() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        pj = home / ".gemini" / "config" / "plugins" / "cbm" / "plugin.json"
        pj.parent.mkdir(parents=True)
        pj.write_text('{"name":"cbm","disabled":false}\n', encoding="utf-8")
        (home / ".claude.json").write_text('{"mcpServers":{}}\n', encoding="utf-8")
        (home / ".codex").mkdir(parents=True)
        vs_dir = (
            home / "Library" / "Application Support" / "Code"
            if sys.platform == "darwin"
            else (home / "AppData" / "Roaming" / "Code" if os.name == "nt" else home / ".config" / "Code")
        )
        vs_dir.mkdir(parents=True)

        with mock.patch.object(tools_mgr, "_is_real_home", return_value=False):
            r_plug = tools_mgr.set_tool_state("cbm", False, home)
            assert "disabled" in r_plug["changed"][0]
            assert json.loads(pj.read_text(encoding="utf-8"))["disabled"] is True

            assert "claude" in tools_mgr.set_tool_state("context7", True, home, agent="claude")["changed"]
            assert "codex" in tools_mgr.set_tool_state("context7", True, home, agent="codex")["changed"]
            assert "vscode" in tools_mgr.set_tool_state("context7", True, home, agent="vscode")["changed"]
            items = tools_mgr.list_tools(home)
            c7 = next(it for it in items if it["name"] == "context7")
            assert {"claude", "codex", "vscode"}.issubset(set(c7["enabled_in"]))
            assert "context7" in tools_mgr.format_tools(items)

            assert "codex" in tools_mgr.set_tool_state("context7", False, home, agent="codex")["changed"]
            assert "vscode" in tools_mgr.set_tool_state("context7", False, home, agent="vscode")["changed"]
            assert not (vs_dir / "User" / "mcp.json").exists()

            for args in (("bogus", True, home), ("context7", True, home, None, "badagent"), ("ruff", True, home)):
                try:
                    tools_mgr.set_tool_state(*args)
                    raise AssertionError("expected ValueError")
                except ValueError:
                    pass
            try:
                tools_mgr._toggle_plugin("egm", True, home, False)
                raise AssertionError("expected ValueError")
            except ValueError:
                pass


def test_memory_modules() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = root / "store"
        repo = root / "proj"
        (repo / ".git").mkdir(parents=True)
        (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = git@github.com:o/r.git\n', encoding="utf-8")
        info = mem_paths.resolve_project(cwd=repo)
        assert info["remote"] == "github.com/o/r"
        assert mem_paths.resolve_project("https://github.com/a/b.git")["name"] == "b"
        assert mem_paths.resolve_project("plainname")["remote"] is None

        mem_paths.ensure_project(store, info["key"], {"name": info["name"]})
        mem_paths.ensure_project(store, info["key"], {"dir": str(repo), "remote": info["remote"]})
        pj = store / "projects" / info["key"] / "PROJECT.json"
        assert json.loads(pj.read_text(encoding="utf-8"))["dir"] == str(repo)

        wt = root / "wt"
        wt.mkdir()
        (wt / ".git").write_text(f"gitdir: {repo / '.git'}\n", encoding="utf-8")
        assert mem_paths._read_git_origin(wt) == "github.com/o/r"

        bcfg = root / "backup321" / "config.json"
        bcfg.parent.mkdir(parents=True)
        (root / "alt" / "common").mkdir(parents=True)
        bcfg.write_text('{"localRoot": "~/alt"}\n', encoding="utf-8")
        assert mem_paths.resolve_default_memory_dir(home=root, env={"BACKUP321_HOME": str(bcfg.parent)}) == (root / "alt" / "common" / "agentic-memory").resolve()

        assert info["key"] in mem_recall.matching_project_keys(store, str(repo))
        hf = root / "hits.json"
        hf.write_text("{corrupt", encoding="utf-8")
        assert mem_recall._read_pending_hits(hf, hf.with_suffix(".lock"), "k") == {}
        assert mem_recall.record_recall_hits(store, ["mem_1"], state_file=hf) == 0
        hf.unlink()
        mem_dir = store / "global" / "semantic"
        mem_dir.mkdir(parents=True)
        _make_mem(mem_dir / "mem_1.md", "mem_1", "Alpha note", "See scripts/no_such_file_xyz.py for details.", strength=0.2, created="2020-01-01T00:00:00.000Z")
        _make_mem(mem_dir / "mem_2.md", "mem_2", "Alpha note", "See scripts/no_such_file_xyz.py for details.", strength=0.9)
        assert mem_recall.record_recall_hits(store, ["mem_1"], state_file=hf) == 1
        assert mem_recall.flush_recall_hits(store, state_file=hf) == 1

        # Conflicts & sync
        (mem_dir / "mem_1.md.conflict-1").write_text("garbage", encoding="utf-8")
        _make_mem(mem_dir / "mem_3.md.conflict-1", "mem_3", "New", "body")
        (store / "global" / "archive").mkdir(parents=True)
        (store / "global" / "archive" / "a.md").write_text("## One\nbody\n", encoding="utf-8")
        (store / "global" / "archive" / "a.md.conflict-1").write_text("## One\nold\n## Two\nnew\n", encoding="utf-8")
        (store / "global" / "stats.json").write_text('{"total_remembered": 2}', encoding="utf-8")
        (store / "global" / "stats.json.conflict-1").write_text('{"total_remembered": 5, "consolidation_runs": [{"id": 1}]}', encoding="utf-8")
        (store / "INDEX.md.conflict-1").write_text("x", encoding="utf-8")
        (store / "global" / "hippo.db.conflict-1").write_bytes(b"x")
        (store / ".appforge-memory.lock.conflict-1").write_text("x", encoding="utf-8")
        res = mem_sync.sync_store(store)
        assert res["reconciled"] >= 5 and res["reindexed"] is True
        assert json.loads((store / "global" / "stats.json").read_text(encoding="utf-8"))["total_remembered"] == 5

        assert mem_lock._pid_is_dead(os.getpid()) is False
        assert mem_lock._pid_is_dead(0) is False
        lk = root / "test.lock"
        lk.write_text(f"{os.getpid()}:abc\n0\n", encoding="utf-8")
        assert mem_lock._try_reclaim_stale(lk, stale_seconds=60.0) is False
        old = time.time() - 120
        os.utime(lk, (old, old))
        assert mem_lock._try_reclaim_stale(lk, stale_seconds=60.0) is True
        lk.write_text(f"{os.getpid()}:live\n0\n", encoding="utf-8")
        try:
            with mem_lock.with_file_lock(lk, timeout_s=0.05, stale_seconds=60.0):
                raise AssertionError("expected TimeoutError")
        except TimeoutError:
            pass

        rep = mem_audit.audit_store(store, repo_root=REPO, now=datetime.datetime(2027, 1, 1, tzinfo=datetime.timezone.utc))
        txt = mem_audit.format_audit(rep)
        assert "[DUP" in txt and "[STALE]" in txt and "[MISSING]" in txt


def test_yaml_frontmatter() -> None:
    doc = (
        "---\nname: demo\nflag: true\ndesc: >-\n  first line\n  second line\n\n  para two\n"
        "lit: |\n  a\n  b\ntags: ['it''s', \"a,b\"]\nnested:\n  k: v\nitems:\n  - one\n  - two\n---\nBody\n"
    )
    fm, body = yaml_frontmatter.split_frontmatter(doc)
    assert body == "Body" and fm["flag"] is True and fm["lit"] == "a\nb"
    assert fm["desc"] == "first line second line\npara two" and fm["tags"] == ["it's", "a,b"]
    assert fm["nested"] == {"k": "v"} and fm["items"] == ["one", "two"]
    assert yaml_frontmatter.fmt_yaml_val(["a", "b"]) == '["a", "b"]'
    assert yaml_frontmatter.parse_memory_val("3.5") == 3.5 and yaml_frontmatter.fmt_memory_val(3.0) == "3"
    assert yaml_frontmatter.fmt_memory_val(None) == "null"
    with tempfile.TemporaryDirectory() as tmp:
        bad = Path(tmp) / "bad.md"
        bad.write_text("no frontmatter", encoding="utf-8")
        try:
            yaml_frontmatter.parse_memory_md(bad)
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
        good = Path(tmp) / "good.md"
        good.write_text("---\nitems:\n  - a\n  - b\n---\nTitle\n", encoding="utf-8")
        assert yaml_frontmatter.parse_memory_md(good)[0]["items"] == ["a", "b"]


def main() -> int:
    tests = (test_doctor_checks, test_budget, test_common, test_usage_and_providers, test_tools_mgr, test_memory_modules, test_yaml_frontmatter)
    for fn in tests:
        fn()
        print(f"ok {fn.__name__}")
    print(f"\nCore library wave 4 tests passed ({len(tests)} suites).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
