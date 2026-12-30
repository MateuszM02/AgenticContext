"""Lifecycle, Stop, drift, recall, and dispatch_stop tests backing hooks/test_new_hooks.py."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _test_guard_hooks import HERE, git, init_repo, run_hook


def test_verify_stop() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        sentinel = tmp / "sentinel.json"
        env = {"AGENTIC_VERIFY_SENTINEL_FILE": str(sentinel), "AGENTIC_VERIFY_ALLOW_TEMP": "1"}
        repo = init_repo(tmp / "proj")
        (repo / "hooks").mkdir()
        (repo / "hooks" / "test_hooks.py").write_text("import sys; sys.exit(1)\n", encoding="utf-8")
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")

        base = {"cwd": str(repo), "terminationReason": "NO_TOOL_CALL", "fullyIdle": True}
        assert run_hook("verify_stop.py", base, env, args=("--format", "agy")) == {}

        (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
        for patch in ({"fullyIdle": False}, {"continuationActive": True}, {"agentId": "sub-1"}, {"terminationReason": "ERROR"}):
            assert run_hook("verify_stop.py", {**base, **patch}, env, args=("--format", "agy")) == {}, patch

        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        (repo / "README.md").write_text("doc\n", encoding="utf-8")
        assert run_hook("verify_stop.py", base, env, args=("--format", "agy")) == {}

        (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
        r1 = run_hook("verify_stop.py", base, env, args=("--format", "agy"))
        assert r1.get("decision") == "continue" and "failed" in r1.get("reason", ""), r1
        assert run_hook("verify_stop.py", {"cwd": str(repo)}, env, args=("--format", "claude")).get("decision") == "block"
        assert run_hook("verify_stop.py", base, env, args=("--format", "agy")) == {}

        sentinel.unlink(missing_ok=True)
        (repo / "hooks" / "test_hooks.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
        assert run_hook("verify_stop.py", base, env, args=("--format", "agy")) == {}


def test_drift_notify() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        state = tmp / "drift-state.json"
        env = {"AGENTIC_DRIFT_STATE_FILE": str(state), "AGENTIC_DRIFT_ALLOW_TEMP": "1", "HOME": str(tmp)}
        ws = init_repo(tmp / "main_app")
        (ws / "data.conflict1").write_text("x", encoding="utf-8")

        sib = init_repo(tmp / "shared_lib")
        (sib / "a.py").write_text("v1\n", encoding="utf-8")
        git(sib, "add", ".")
        git(sib, "commit", "-q", "-m", "v1")
        dep = ws / "dependencies" / "shared_lib"
        subprocess.run(["git", "clone", "-q", str(sib), str(dep)], check=True)
        (sib / "a.py").write_text("v2\n", encoding="utf-8")
        git(sib, "add", ".")
        git(sib, "commit", "-q", "-m", "v2")

        (ws / "package.json").write_text('{"name":"a"}\n', encoding="utf-8")
        (ws / "package-lock.json").write_text("{}\n", encoding="utf-8")
        old_t = time.time() - 120
        os.utime(ws / "package-lock.json", (old_t, old_t))

        payload = {"hookEventName": "PostInvocation", "conversationId": "conv-1", "cwd": str(ws)}
        r1 = run_hook("drift_notify.py", payload, env)
        steps = r1.get("injectSteps") or []
        assert len(steps) == 1, r1
        sm = steps[0]["systemMessage"]
        assert sm["systemMessage"] == "", sm
        md = sm["metadata"]["user_markdown"]
        assert "conflict" in md and "shared_lib" in md and "package-lock.json" in md, md
        assert run_hook("drift_notify.py", payload, env) == {}


def test_session_start_optional_tools() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        (tmp / ".local" / "bin").mkdir(parents=True)
        (tmp / ".local" / "bin" / "skillspector").write_text("#!/bin/sh\n", encoding="utf-8")
        plug_off = tmp / ".gemini" / "config" / "plugins" / "egm"
        plug_off.mkdir(parents=True)
        (plug_off / "plugin.json").write_text('{"name":"egm","disabled":true}\n', encoding="utf-8")
        plug_on = tmp / ".gemini" / "config" / "plugins" / "active"
        plug_on.mkdir(parents=True)
        (plug_on / "plugin.json").write_text('{"name":"active"}\n', encoding="utf-8")

        env = {"HOME": str(tmp), "USERPROFILE": str(tmp), "AGENTIC_AGENTS_DIR": "", "APPFORGE_MEMORY_DIR": str(tmp / "nomem")}
        r = run_hook("session_start.py", {"workspacePath": str(tmp)}, env, args=("--format", "agy"))
        msg = r["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "skillspector" in msg and "egm" in msg and "active" not in msg and len(msg.splitlines()) == 1, msg
        assert run_hook("session_start.py", {"workspacePath": str(tmp)}, {**env, "AGENTIC_DISABLE_TOOLS_HINT": "1"}, args=("--format", "agy")) == {}


def test_memory_recall_and_tracking() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        store = tmp / "store"
        ep = store / "global" / "episodic"
        proj_ep = store / "projects" / "demo-repo" / "episodic"
        ep.mkdir(parents=True)
        proj_ep.mkdir(parents=True)
        (store / "projects" / "demo-repo" / "PROJECT.json").write_text(
            json.dumps({"key": "demo-repo", "name": "demo-repo", "dir": str(tmp / "demo-repo")}), encoding="utf-8",
        )
        cli = str(HERE.parent / "scripts" / "memory_store.py")
        id_g = subprocess.run(
            [sys.executable, "-I", cli, "--store", str(store), "write", "--kind", "pitfall",
             "--title", "ddgs region wt-wt DNSError",
             "--body", "Passing region='wt-wt' raises DNSError against wt.wikipedia.org; omit region or use us-en."],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        id_p = subprocess.run(
            [sys.executable, "-I", cli, "--store", str(store), "write", "--kind", "decision",
             "--scope", "project", "--project", "demo-repo", "--title", "Use pgvector index for demo-repo",
             "--body", "Store embeddings with ivfflat index on PostgreSQL."],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        fake_tok = "ghp_" + "a1B2" * 9
        (ep / "mem_secret00001.md").write_text(
            "---\nid: mem_secret00001\ncreated: \"2026-12-20T00:00:00.000Z\"\nlast_retrieved: \"2026-12-20T00:00:00.000Z\"\n"
            f"retrieval_count: 0\nstrength: 1\nhalf_life_days: 365\nlayer: episodic\ntags: [pitfall]\npinned: false\n---\n\nLeak ddgs secret\n\nToken is {fake_tok}\n",
            encoding="utf-8",
        )

        hits_file = tmp / "hits.json"
        env = {
            "APPFORGE_MEMORY_DIR": str(store),
            "AGENTIC_RECALL_DEDUP_FILE": str(tmp / "dedup.json"),
            "AGENTIC_RECALL_HITS_FILE": str(hits_file),
            "AGENTIC_STOP_WATERMARK_FILE": str(tmp / "wm.json"),
        }
        for tgt in ("agy", "claude", "codex", "copilot", "cursor"):
            t_env = {**env, "AGENTIC_RECALL_DEDUP_FILE": str(tmp / f"dedup-{tgt}.json")}
            ev = (
                {"conversationId": f"c-{tgt}", "lastUserInput": "Why does ddgs throw DNSError with wt-wt?", "cwd": str(tmp / "demo-repo")}
                if tgt == "agy"
                else {"session_id": f"c-{tgt}", "prompt": "Why does ddgs throw DNSError with wt-wt?", "cwd": str(tmp / "demo-repo")}
            )
            blob = json.dumps(run_hook("memory_recall.py", ev, t_env, args=("--target", tgt, "--event", "prompt")))
            assert "us-en" in blob and fake_tok not in blob, (tgt, blob)
            assert run_hook("memory_recall.py", ev, t_env, args=("--target", tgt, "--event", "prompt")) == {}

        assert run_hook("memory_recall.py", {"conversationId": "c-miss", "lastUserInput": "Please fix the typo and commit and push", "cwd": str(tmp / "demo-repo")}, env, args=("--target", "agy", "--event", "prompt")) == {}
        assert run_hook(
            "memory_recall.py",
            {
                "conversationId": "c-noisy",
                "lastUserInput": "Always review carefully, verify minimal static settings, apply clean naming examples, and check threshold relevance without nonsense",
                "cwd": str(tmp / "demo-repo"),
            },
            env,
            args=("--target", "agy", "--event", "prompt"),
        ) == {}

        # Dynamic 0..10 recall + strict cap at 10 + adaptive body truncation (<=100 chars when >=7 hits)
        dyn_store = tmp / "dyn_store"
        dyn_ep = dyn_store / "global" / "episodic"
        dyn_ep.mkdir(parents=True)
        long_body = ("pgvector ivfflat postgresql embeddings tuning detail " * 8).strip()
        for idx in range(12):
            (dyn_ep / f"mem_dyn{idx:05d}.md").write_text(
                f"---\nid: mem_dyn{idx:05d}\ncreated: \"2026-12-20T00:00:00.000Z\"\nlast_retrieved: \"2026-12-20T00:00:00.000Z\"\n"
                f"retrieval_count: 0\nstrength: 1\nhalf_life_days: 365\nlayer: episodic\ntags: [pattern]\npinned: false\n---\n\n"
                f"pgvector ivfflat index note {idx}\n\n{long_body}\n",
                encoding="utf-8",
            )
        for idx in range(20):
            (dyn_ep / f"mem_bg{idx:05d}.md").write_text(
                f"---\nid: mem_bg{idx:05d}\ncreated: \"2026-12-20T00:00:00.000Z\"\nlast_retrieved: \"2026-12-20T00:00:00.000Z\"\n"
                f"retrieval_count: 0\nstrength: 1\nhalf_life_days: 365\nlayer: episodic\ntags: [fact]\npinned: false\n---\n\n"
                f"background topic {idx}\n\nUnrelated corpus filler {idx} zebra mango quartz.\n",
                encoding="utf-8",
            )
        # Stemming check: singular/plural of same non-rare word ("widget"/"widgets") alone must NOT pass multi-term gate
        (dyn_ep / "mem_stem00001.md").write_text(
            "---\nid: mem_stem00001\ncreated: \"2026-12-20T00:00:00.000Z\"\nlast_retrieved: \"2026-12-20T00:00:00.000Z\"\n"
            "retrieval_count: 0\nstrength: 1\nhalf_life_days: 365\nlayer: episodic\ntags: [lesson]\npinned: false\n---\n\n"
            "widget widgets\n\nCommon alpha beta widget note.\n",
            encoding="utf-8",
        )
        for idx in range(5):
            (dyn_ep / f"mem_wpad{idx:04d}.md").write_text(
                f"---\nid: mem_wpad{idx:04d}\ncreated: \"2026-12-20T00:00:00.000Z\"\nlast_retrieved: \"2026-12-20T00:00:00.000Z\"\n"
                f"retrieval_count: 0\nstrength: 1\nhalf_life_days: 365\nlayer: episodic\ntags: [lesson]\npinned: false\n---\n\n"
                f"widget pad {idx}\n\nExtra widget filler {idx}.\n",
                encoding="utf-8",
            )
        dyn_env = {**env, "APPFORGE_MEMORY_DIR": str(dyn_store), "AGENTIC_RECALL_DEDUP_FILE": str(tmp / "dedup-dyn.json")}
        r_dyn = run_hook("memory_recall.py", {"conversationId": "c-dyn1", "lastUserInput": "pgvector ivfflat index tuning", "cwd": str(tmp)}, dyn_env, args=("--target", "agy", "--event", "prompt"))
        dyn_msg = r_dyn["injectSteps"][0]["systemMessage"]["systemMessage"]
        dyn_lines = [ln for ln in dyn_msg.splitlines() if ln.startswith("- [")]
        assert len(dyn_lines) == 10, f"expected cap of 10, got {len(dyn_lines)}:\n{dyn_msg}"
        assert all(len(ln.split("): ", 1)[1]) <= 100 for ln in dyn_lines), dyn_lines
        r_cap = run_hook("memory_recall.py", {"conversationId": "c-dyn2", "lastUserInput": "pgvector ivfflat index tuning", "cwd": str(tmp)}, {**dyn_env, "AGENTIC_JIT_MAX_MEMORIES": "4"}, args=("--target", "agy", "--event", "prompt"))
        cap_lines = [ln for ln in r_cap["injectSteps"][0]["systemMessage"]["systemMessage"].splitlines() if ln.startswith("- [")]
        assert len(cap_lines) == 4, cap_lines
        r_hi = run_hook("memory_recall.py", {"conversationId": "c-dyn3", "lastUserInput": "pgvector ivfflat index tuning", "cwd": str(tmp)}, {**dyn_env, "AGENTIC_JIT_MIN_SCORE": "50"}, args=("--target", "agy", "--event", "prompt"))
        assert r_hi == {}, r_hi
        r_stem = run_hook("memory_recall.py", {"conversationId": "c-stem", "lastUserInput": "widget widgets", "cwd": str(tmp)}, dyn_env, args=("--target", "agy", "--event", "prompt"))
        assert r_stem == {}, f"plural/singular double-counted: {r_stem}"
        r_err = run_hook("memory_recall.py", {"session_id": "c-err", "error": "ddgs.exceptions.DNSError: wt-wt failed", "tool_input": {"command": "python3 search.py"}, "cwd": str(tmp / "demo-repo")}, env, args=("--target", "claude", "--event", "error"))
        assert "us-en" in json.dumps(r_err) and "Known pitfall" in json.dumps(r_err), r_err

        tx = tmp / "agy_err.jsonl"
        tx.write_text("\n".join([json.dumps({"type": "USER_INPUT", "content": "Run search script"}), json.dumps({"type": "TOOL_RESPONSE", "error": "DNSError on ddgs region wt-wt"})]) + "\n", encoding="utf-8")
        env_tx = {**env, "AGENTIC_RECALL_DEDUP_FILE": str(tmp / "dedup-tx.json")}
        run_hook("memory_recall.py", {"conversationId": "c-tx", "invocationNum": 1, "lastUserInput": "Run search script", "cwd": str(tmp / "demo-repo")}, env_tx, args=("--target", "agy", "--event", "prompt"))
        r_tx = run_hook("memory_recall.py", {"conversationId": "c-tx", "invocationNum": 2, "lastUserInput": "Run search script", "transcriptPath": str(tx), "cwd": str(tmp / "demo-repo")}, env_tx, args=("--target", "agy", "--event", "prompt"))
        assert "us-en" in json.dumps(r_tx) and "Known pitfall" in json.dumps(r_tx), r_tx

        assert hits_file.is_file(), "pending-recall-hits.json not created"
        run_hook("session_end.py", {"terminationReason": "done"}, env, args=("--format", "agy", "--event", "session_end"))
        assert "retrieval_count: 1" in (ep / f"{id_g.split(':')[1]}.md").read_text(encoding="utf-8")

        ss_msg = run_hook("session_start.py", {"workspacePath": str(tmp / "demo-repo")}, env, args=("--format", "agy"))["injectSteps"][0]["systemMessage"]["systemMessage"]
        assert "ivfflat index" in ss_msg and id_p.split(":")[-1] in ss_msg and fake_tok not in ss_msg, ss_msg

        for fname, lines, expect_prompt in (
            ("qa.jsonl", [{"step_index": 0, "type": "USER_INPUT", "content": "x" * 120}], False),
            ("one_cmd.jsonl", [{"step_index": 0, "type": "USER_INPUT", "content": "Check git status"}, {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git status"}}]}], False),
            ("two_cmds.jsonl", [{"step_index": 0, "type": "USER_INPUT", "content": "Debug test"}, {"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "pytest"}}]}, {"step_index": 2, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command", "args": {"CommandLine": "git diff"}}]}], True),
        ):
            tx_p = tmp / fname
            tx_p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            rs = run_hook("session_end.py", {"conversationId": f"stop-{fname}", "terminationReason": "NO_TOOL_CALL", "continuationActive": False, "cwd": "/workspace/demo-repo", "transcriptPath": str(tx_p)}, env, args=("--format", "agy", "--event", "stop"))
            assert (rs.get("decision") == "continue") is expect_prompt, (fname, rs)

        # >128 KB Claude transcript with tool_result ("type":"user") must still scan back to real human prompt
        big_tx = tmp / "claude_big.jsonl"
        big_lines = [
            json.dumps({"type": "user", "message": {"content": "Fix the big module"}}),
            json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": "/workspace/demo-repo/a.py"}}]}}),
            json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "x" * 160000}]}}),
        ]
        big_tx.write_text("\n".join(big_lines) + "\n", encoding="utf-8")
        spec_se = importlib.util.spec_from_file_location("se_tail_mod", HERE / "session_end.py")
        assert spec_se and spec_se.loader
        se_tail = importlib.util.module_from_spec(spec_se)
        spec_se.loader.exec_module(se_tail)
        info_big = se_tail._inspect_turn_transcript(str(big_tx), is_agy=False)
        assert info_big is not None and info_big["mutating_count"] == 1 and "Fix the big module" in str(info_big["user_text"]), info_big


def test_dispatch_stop() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        repo = tmp / "repo"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "Test")
        (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "init")

        wm, vs_state, mem = tmp / "wm.json", tmp / "vs.json", tmp / "mem"
        mem.mkdir()
        env = dict(
            os.environ,
            APPFORGE_MEMORY_DIR=str(mem),
            AGENTIC_STOP_WATERMARK_FILE=str(wm),
            AGENTIC_VERIFY_SENTINEL_FILE=str(vs_state),
            AGENTIC_VERIFY_ALLOW_TEMP="1",
            AGENTIC_VERIFY_CMD=f"{sys.executable} -c \"import sys; print('boom'); sys.exit(1)\"",
        )
        agy_tx = tmp / "agy.jsonl"
        agy_tx.write_text("\n".join([json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "fix bug"}), json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "edit_file", "args": {"Path": str(repo / "app.py")}}]})]) + "\n", encoding="utf-8")
        cl_tx = tmp / "cl.jsonl"
        cl_tx.write_text("\n".join([json.dumps({"type": "user", "message": {"content": "fix bug"}}), json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit", "input": {"file_path": str(repo / "app.py")}}]}})]) + "\n", encoding="utf-8")

        (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
        r_fail = run_hook("dispatch.py", {"conversationId": "c-fail", "terminationReason": "NO_TOOL_CALL", "cwd": str(repo), "transcriptPath": str(agy_tx)}, env, args=("--target", "agy", "--event", "stop"))
        assert r_fail.get("decision") == "continue" and "boom" in r_fail.get("reason", ""), r_fail
        assert not wm.exists(), "watermark must not be written when verify_stop blocks"
        r_cu_fail = run_hook("dispatch.py", {"cwd": str(repo), "transcript_path": str(cl_tx), "session_id": "cu-1"}, env, args=("--target", "cursor", "--event", "stop"))
        assert "followup_message" in r_cu_fail and "boom" in r_cu_fail["followup_message"], r_cu_fail

        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "clean")
        env_ok = dict(env, AGENTIC_VERIFY_CMD=f"{sys.executable} -c \"import sys; sys.exit(0)\"")
        assert subprocess.run([sys.executable, "-I", str(HERE / "dispatch.py"), "--target", "claude", "--event", "stop"], input="{invalid json", capture_output=True, text=True, env=env_ok, timeout=10).returncode == 0
        r_ag = subprocess.run([sys.executable, "-I", str(HERE / "dispatch.py"), "--target", "agy", "--event", "stop"], input="{invalid json", capture_output=True, text=True, env=env_ok, timeout=10)
        assert r_ag.returncode == 0 and r_ag.stdout.strip() == "{}", (r_ag.returncode, r_ag.stdout, r_ag.stderr)

        spec = importlib.util.spec_from_file_location("dp_stop_mod", HERE / "dispatch.py")
        assert spec and spec.loader
        import unittest.mock
        import verify_stop as _vs

        with unittest.mock.patch.object(_vs.os, "name", "nt"):
            assert _vs._split_cmd(r'C:\Python312\python.exe -c "import sys; print(\'boom\')"') == [
                r"C:\Python312\python.exe", "-c", r"import sys; print(\'boom\')"
            ]
        dp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dp)
        import session_end as se_mod

        orig_is_temp = se_mod._is_temp_dir
        orig_env = {k: os.environ.get(k) for k in ("AGENTIC_STOP_WATERMARK_FILE", "APPFORGE_MEMORY_DIR", "AGENTIC_VERIFY_ALLOW_TEMP", "AGENTIC_VERIFY_CMD")}
        try:
            se_mod._is_temp_dir = lambda _p: False
            os.environ["AGENTIC_STOP_WATERMARK_FILE"] = str(wm)
            os.environ["APPFORGE_MEMORY_DIR"] = str(mem)
            os.environ["AGENTIC_VERIFY_ALLOW_TEMP"] = "1"
            os.environ["AGENTIC_VERIFY_CMD"] = f"{sys.executable} -c \"import sys; sys.exit(0)\""
            _, out_agy = dp.evaluate_stop({"conversationId": "c-ok", "terminationReason": "NO_TOOL_CALL", "cwd": str(repo), "transcriptPath": str(agy_tx)}, "agy")
            assert json.loads(out_agy)["decision"] == "continue" and "memory" in out_agy.lower(), out_agy
            _, out_cl = dp.evaluate_stop({"session_id": "s-ok", "cwd": str(repo), "transcript_path": str(cl_tx)}, "claude")
            assert json.loads(out_cl)["decision"] == "block" and "memory" in out_cl.lower(), out_cl
            _, out_cu = dp.evaluate_stop({"session_id": "cu-ok", "cwd": str(repo), "transcript_path": str(cl_tx)}, "cursor")
            assert "followup_message" in json.loads(out_cu), out_cu
            assert wm.is_file(), "watermark should be recorded when reflection fires"
        finally:
            se_mod._is_temp_dir = orig_is_temp
            for k, v in orig_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def test_subscription_usage_alerts() -> None:
    repo = HERE.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from agentic import usage

    now = 2_000_000_000.0
    future = now + 7200.0
    past = now - 60.0
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        cache = tmp / "usage-cache.json"
        dedup = tmp / "dedup.json"
        store = tmp / "mem"
        store.mkdir()

        # 1. Exact live `agy usage --json` schema + active-pool isolation (3p low must NOT trigger gemini caution)
        raw_agy = {
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {"id": "gemini-weekly", "window": "weekly", "remaining_fraction": 0.71, "reset_time": future + 86400},
                                {"id": "gemini-5h", "window": "5h", "remaining_fraction": 0.95, "reset_time": future},
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {"id": "3p-weekly", "window": "weekly", "remaining_fraction": 0.05, "reset_time": future + 86400},
                                {"id": "3p-5h", "window": "5h", "remaining_fraction": 0.04, "reset_time": future},
                            ],
                        },
                    ]
                },
            }
        }
        snap = usage.parse_agy_usage_json(raw_agy, now=now)
        assert snap is not None and len(snap["buckets"]) == 4, snap
        usage._save_provider("agy", snap, cache_file=cache)
        gem_ok = usage.evaluate_usage_alert("agy", ev={"model": "gemini-neon"}, now=now, allow_bg_refresh=False, cache_file=cache)
        tp_crit = usage.evaluate_usage_alert("agy", ev={"model": "claude-opus-5-5"}, now=now, allow_bg_refresh=False, cache_file=cache)
        assert gem_ok and gem_ok["level"] == "ok" and gem_ok["pool"] == "gemini", gem_ok
        assert tp_crit and tp_crit["level"] == "critical" and tp_crit["pool"] == "3p", tp_crit

        # 2. statusline.py writes claude rate_limits without changing stdout; expired buckets dropped
        sl_in = json.dumps({
            "model": {"display_name": "Sonnet"},
            "rate_limits": {
                "five_hour": {"used_percentage": 80.0, "resets_at": future},
                "seven_day": {"used_percentage": 99.0, "resets_at": past},
            },
        })
        sl_env = {**os.environ, "AGENTIC_USAGE_CACHE_FILE": str(cache)}
        r_sl = subprocess.run([sys.executable, "-I", str(repo / "scripts" / "statusline.py")], input=sl_in, env=sl_env, capture_output=True, text=True, check=True)
        assert "Sonnet | 5h 80% | 7d 99%" in r_sl.stdout, r_sl.stdout
        cl_alert = usage.evaluate_usage_alert("claude", now=now, allow_bg_refresh=False, cache_file=cache)
        assert cl_alert and cl_alert["level"] == "warn" and len(cl_alert["buckets"]) == 1 and cl_alert["min_pct"] == 20.0, cl_alert

        # 3. Codex rollout-*.jsonl tail parsing (skips rate_limits: null, reads newest valid)
        cx_home = tmp / "cx_home"
        sess = cx_home / ".codex" / "sessions" / "2026" / "12" / "28"
        sess.mkdir(parents=True)
        (sess / "rollout-1.jsonl").write_text(
            "\n".join([
                json.dumps({"timestamp": now - 10, "type": "event_msg", "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 92.0, "resets_at": future}, "secondary": {"used_percent": 30.0, "resets_at": future + 86400}}}}),
                json.dumps({"timestamp": now, "type": "event_msg", "payload": {"type": "token_count", "rate_limits": None}}),
            ]) + "\n",
            encoding="utf-8",
        )
        cx_snap = usage.read_codex_rollout_usage(home=cx_home, now=now)
        assert cx_snap and cx_snap["buckets"][0]["remaining_pct"] == 8.0, cx_snap

        # 4. Cursor graceful no-op
        assert usage.evaluate_usage_alert("cursor", now=now, allow_bg_refresh=False, cache_file=cache) is None

        # 5. Healthy session_start emits 0 tokens; SHOW_HEALTHY=1 emits summary; low quota emits caution
        base_env = {
            "HOME": str(tmp),
            "USERPROFILE": str(tmp),
            "APPFORGE_MEMORY_DIR": str(store),
            "AGENTIC_AGENTS_DIR": "",
            "AGENTIC_DISABLE_TOOLS_HINT": "1",
            "AGENTIC_USAGE_CACHE_FILE": str(cache),
            "AGENTIC_RECALL_DEDUP_FILE": str(dedup),
        }
        ss_ok = run_hook("session_start.py", {"workspacePath": str(tmp)}, base_env, args=("--format", "agy"))
        assert ss_ok == {}, ss_ok
        ss_show = run_hook("session_start.py", {"workspacePath": str(tmp)}, {**base_env, "AGENTIC_USAGE_SHOW_HEALTHY": "1"}, args=("--format", "agy"))
        assert "71%" in json.dumps(ss_show) or "95%" in json.dumps(ss_show), ss_show

        # 6. memory_recall.py tier dedup: 0 tokens when healthy; warn once; silent on repeat; re-emits on warn -> critical
        mr_ok = run_hook("memory_recall.py", {"conversationId": "u1", "lastUserInput": "Fix typo", "cwd": str(tmp)}, base_env, args=("--target", "agy", "--event", "prompt"))
        assert mr_ok == {}, mr_ok
        raw_agy["command"]["data"]["groups"][0]["buckets"][1]["remaining_fraction"] = 0.20
        usage._save_provider("agy", usage.parse_agy_usage_json(raw_agy, now=time.time()), cache_file=cache)
        mr_w1 = run_hook("memory_recall.py", {"conversationId": "u1", "lastUserInput": "Next prompt", "cwd": str(tmp)}, base_env, args=("--target", "agy", "--event", "prompt"))
        assert "quota low" in json.dumps(mr_w1).lower(), mr_w1
        mr_w2 = run_hook("memory_recall.py", {"conversationId": "u1", "lastUserInput": "Third prompt", "cwd": str(tmp)}, base_env, args=("--target", "agy", "--event", "prompt"))
        assert mr_w2 == {}, mr_w2
        raw_agy["command"]["data"]["groups"][0]["buckets"][1]["remaining_fraction"] = 0.07
        usage._save_provider("agy", usage.parse_agy_usage_json(raw_agy, now=time.time()), cache_file=cache)
        mr_c1 = run_hook("memory_recall.py", {"conversationId": "u1", "lastUserInput": "Fourth prompt", "cwd": str(tmp)}, base_env, args=("--target", "agy", "--event", "prompt"))
        assert "quota critical" in json.dumps(mr_c1).lower(), mr_c1

        # 7. CLI smoke test: agentic-context usage --json
        cli_env = {**os.environ, "AGENTIC_USAGE_CACHE_FILE": str(cache)}
        r_cli = subprocess.run([sys.executable, "-I", str(repo / "scripts" / "agentic_cli.py"), "usage", "--json"], env=cli_env, capture_output=True, text=True, check=True)
        parsed = json.loads(r_cli.stdout)
        assert parsed["agy"]["pools"]["gemini"]["level"] == "critical" and parsed["cursor"]["available"] is False, parsed

        # 8. Temp-dir / reset-less synthetic statusline run must NOT pollute usage-cache.json
        xdg_tmp = tmp / "xdg_state"
        no_pollute_env = {k: v for k, v in os.environ.items() if k != "AGENTIC_USAGE_CACHE_FILE"}
        no_pollute_env["XDG_STATE_HOME"] = str(xdg_tmp)
        syn_in = json.dumps({
            "model": {"display_name": "Claude Sonnet"},
            "workspace": {"current_dir": str(tmp)},
            "rate_limits": {"five_hour": {"used_percentage": 42}, "seven_day": {"used_percentage": 18}},
        })
        subprocess.run([sys.executable, "-I", str(repo / "scripts" / "statusline.py")], input=syn_in, env=no_pollute_env, capture_output=True, text=True, check=True)
        assert not (xdg_tmp / "agentic-context" / "usage-cache.json").exists(), "synthetic statusline polluted cache"

        # 9. resets_at=None buckets expire after window duration (5h / 7d)
        stale_5h = [{"pool": "default", "window": "5h", "remaining_pct": 20.0, "resets_at": None}]
        assert usage._active_buckets(stale_5h, now=now, updated_at=now - (5 * 3600 + 10)) == []
        assert len(usage._active_buckets(stale_5h, now=now, updated_at=now - 600)) == 1
