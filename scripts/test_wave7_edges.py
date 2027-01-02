#!/usr/bin/env python3
"""Wave 7 offline tests for remaining high-value edge paths across CLI, hooks, GitHub, and web_research."""
from __future__ import annotations

import argparse
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "hooks") not in sys.path:
    sys.path.insert(0, str(REPO / "hooks"))

import hook_adapter  # noqa: E402
import install as install_mod  # noqa: E402
import memory_recall  # noqa: E402
from agentic import cli_extensions, cli_repo, cli_update, github_client  # noqa: E402
from agentic.extensions import manager as ext_mgr  # noqa: E402
from agentic.installer import deps, hooks_sync  # noqa: E402
from scripts import web_research  # noqa: E402


def test_update_and_ext_select() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        state = {"head_sha": "aaa", "remote_sha": "bbb", "ahead": 1}
        ns_fd = argparse.Namespace(force=True, dry_run=True)
        msgs: list[str] = []
        assert cli_update._handle_up_to_date(ns_fd, root, root, "origin", "main", "1.0.0", state, False, [], msgs.append, lambda *_: False, lambda *_: 0) == 0
        assert any("dry-run: would reset" in m for m in msgs)

        ns_f = argparse.Namespace(force=True, dry_run=False)
        calls: list[list[str] | None] = []
        with mock.patch.object(cli_update, "_git_run", return_value=(True, "")):
            rc = cli_update._handle_up_to_date(ns_f, root, root, "origin", "main", "1.0.0", state, True, ["--yes"], lambda _: None, lambda *_: False, lambda _r, fl: calls.append(fl) or 0)
        assert rc == 0 and calls == [["--yes", "--quiet-notes"]]
        with mock.patch.object(cli_update, "_git_run", return_value=(False, "locked")):
            assert cli_update._handle_up_to_date(ns_f, root, root, "origin", "main", "1.0.0", state, True, [], lambda _: None, lambda *_: False, lambda *_: 0) == 1

        ns_nf = argparse.Namespace(force=False, dry_run=True)
        st0 = {"head_sha": "aaa", "remote_sha": "aaa", "ahead": 0}
        assert cli_update._handle_up_to_date(ns_nf, root, root, "origin", "main", "1.0.0", st0, False, [], msgs.append, lambda **_: True, lambda *_: 0) == 0
        ns_ref = argparse.Namespace(force=False, dry_run=False)
        assert cli_update._handle_up_to_date(ns_ref, root, root, "origin", "main", "1.0.0", st0, False, [], lambda _: None, lambda **_: True, lambda *_: 7) == 7

        # cli_extensions._cmd_ext_select: cancel + mixed install/remove
        ns_ext = argparse.Namespace(ask=False, profile=None, purge=False)
        with mock.patch.object(cli_extensions, "select_extensions_interactive", return_value=None):
            assert cli_extensions._cmd_ext_select(ns_ext, root, root / "bin", False, root, {"agensi"}) == 0
        with mock.patch.object(cli_extensions, "select_extensions_interactive", return_value={"repos"}), \
                mock.patch.object(cli_extensions, "install_extensions") as m_in, \
                mock.patch.object(cli_extensions, "remove_extensions") as m_rm:
            assert cli_extensions._cmd_ext_select(ns_ext, root, root / "bin", False, root, {"agensi"}) == 0
            assert m_in.call_args[0][0] == ["repos"] and m_rm.call_args[0][0] == ["agensi"]

        # install._apply_extension_flags: interactive mixed add + remove
        ns_ins = argparse.Namespace(home=None, all_extensions=False, extensions="", select_extensions=True, defaults=False)
        with mock.patch.object(install_mod, "get_installed_extensions", return_value=["agensi"]), \
                mock.patch.object(install_mod, "select_extensions_interactive", return_value={"repos"}), \
                mock.patch.object(install_mod, "install_extensions") as m_in, \
                mock.patch.object(install_mod, "remove_extensions") as m_rm:
            install_mod._apply_extension_flags(ns_ins, root, False, True)
            assert m_in.call_args[0][0] == ["repos"] and m_rm.call_args[0][0] == ["agensi"]


def test_cli_repo_ml_and_manager_clis() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        ext_mgr.set_installed_extensions(home, ["ml-repo-search"])
        ns_sm = argparse.Namespace(action="setup-models", target="small", profile=None, language=None, min_stars=None, pushed_within=None)
        assert cli_repo._cmd_repo_ml(ns_sm, home) == 2

        cli_js = home / ".local" / "share" / "agentic-context" / "extensions" / "ml-repo-search" / "cli.mjs"
        cli_js.parent.mkdir(parents=True)
        cli_js.write_text("// stub\n", encoding="utf-8")
        with mock.patch.object(cli_repo.shutil, "which", return_value="/bin/node"), \
                mock.patch.object(cli_repo.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as m_run:
            assert cli_repo._cmd_repo_ml(ns_sm, home) == 0
            assert m_run.call_args[0][0][2:] == ["setup-models", "small"]
            ns_q = argparse.Namespace(action="ml-search", target="vector db", profile="best", language="python", min_stars=50, pushed_within=30)
            assert cli_repo._cmd_repo_ml(ns_q, home) == 0
            argv = m_run.call_args[0][0]
            opts = json.loads(argv[4])
            assert argv[2:4] == ["ml-search", "vector db"] and opts == {"profile": "best", "language": "python", "minStars": 50, "pushedWithinDays": 30}

        # manager optional CLI install/remove
        assert ext_mgr._install_optional_cli("nonexistent-cli") is False
        with mock.patch.object(ext_mgr.shutil, "which", return_value="/bin/present"):
            assert ext_mgr._install_optional_cli("mcp2cli") is False
        with mock.patch.object(ext_mgr.shutil, "which", side_effect=lambda n: "/bin/uv" if n == "uv" else None):
            with mock.patch.object(ext_mgr.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)):
                assert ext_mgr._install_optional_cli("mcp2cli") is True
            with mock.patch.object(ext_mgr.subprocess, "run", side_effect=subprocess.TimeoutExpired("uv", 60)):
                assert ext_mgr._install_optional_cli("mcp2cli") is False
        with mock.patch.object(ext_mgr.shutil, "which", return_value="/bin/mgr"), \
                mock.patch.object(ext_mgr.subprocess, "run") as m_rm:
            ext_mgr._remove_optional_cli("agent-browser")
            ext_mgr._remove_optional_cli("mcp2cli")
            ext_mgr._remove_optional_cli("hurl")
            assert m_rm.call_count == 3

        # deps.ensure_tool: current vs outdated dispatch
        bin_dir = home / "bin"
        bin_dir.mkdir()
        (bin_dir / "rtk").write_text("#!/bin/sh\n", encoding="utf-8")
        meta = {"tools": {"rtk": {"tag": "v2.0.0", "repo": "o/r"}}}
        with mock.patch.object(deps, "load_deps", return_value=meta):
            with mock.patch.object(deps, "out_cmd", return_value="rtk 2.0.0"):
                assert deps.ensure_tool("rtk", bin_dir) is None
            with mock.patch.object(deps, "out_cmd", return_value="rtk 1.0.0"), \
                    mock.patch.object(deps, "_install_tool_posix", return_value="rtk") as m_inst:
                assert deps.ensure_tool("rtk", bin_dir) == "rtk"
                m_inst.assert_called_once()


def test_hooks_and_toml_edges() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tp = root / "transcript.jsonl"
        tp.write_text(json.dumps({"type": "TOOL_RESPONSE", "output": "Traceback (most recent call last): boom"}) + "\n", encoding="utf-8")
        assert "Traceback" in memory_recall._extract_latest_transcript_error(str(tp))
        tp.write_text(json.dumps({"type": "TOOL_RESULT", "output": "all good"}) + "\n", encoding="utf-8")
        assert memory_recall._extract_latest_transcript_error(str(tp)) == ""
        tp.write_text(
            json.dumps({"type": "TOOL_RESPONSE", "output": "Traceback: old"}) + "\n"
            + json.dumps({"type": "USER_INPUT", "text": "hello"}) + "\n",
            encoding="utf-8",
        )
        assert memory_recall._extract_latest_transcript_error(str(tp)) == ""

        # hook_adapter._fast_inprocess_dispatch: memory_commit swallows error; pretool fails closed (exit 2)
        with mock.patch("memory_commit.handle_event", side_effect=RuntimeError("db down")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as buf:
            assert hook_adapter._fast_inprocess_dispatch("memory_commit.py", "post", "codex", {}, {"tool_name": "Bash"}) is True
            assert buf.getvalue().strip() == "{}"
        with mock.patch("dispatch.evaluate_pretool", side_effect=RuntimeError("boom")):
            try:
                hook_adapter._fast_inprocess_dispatch("pretool.py", "pre", "codex", {}, {})
                raise AssertionError("expected SystemExit(2)")
            except SystemExit as exc:
                assert exc.code == 2

        # hooks_sync TOML user preservation
        user_toml = 'model = "keep"\ndup = "old"\n[features]\na = 1\n[profiles.work]\nmodel = "fast"\n'
        cur_toml = 'dup = "new"\n[features]\nb = 2\n'
        codex_toml = root / "config.toml"
        codex_toml.write_text(cur_toml, encoding="utf-8")
        hooks_sync._merge_codex_user_toml(codex_toml, user_toml)
        merged = codex_toml.read_text(encoding="utf-8")
        assert 'model = "keep"' in merged and 'dup = "new"' in merged and 'dup = "old"' not in merged
        assert "[profiles.work]" in merged and 'model = "fast"' in merged


def test_github_and_web_research_edges() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "github.db"
        err404 = HTTPError("https://raw.githubusercontent.com/o/r/main/a", 404, "Not Found", {}, io.BytesIO(b""))
        with mock.patch.object(github_client, "urlopen", side_effect=err404):
            assert github_client._raw_request("o", "r", "main", "a", 1024) is None
        err403 = HTTPError("https://raw.githubusercontent.com/o/r/main/a", 403, "Rate limit", {}, io.BytesIO(b""))
        with mock.patch.object(github_client, "urlopen", side_effect=err403):
            try:
                github_client._raw_request("o", "r", "main", "a", 1024)
                raise AssertionError("expected GitHubError")
            except github_client.GitHubError as exc:
                assert exc.status == 403

        # gh_api recovers from corrupt SQLite DatabaseError
        bad_conn = mock.Mock()
        bad_conn.execute.side_effect = sqlite3.DatabaseError("database disk image is malformed")
        good_conn = mock.Mock()
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value.read.side_effect = [b'{"ok": true}', b""]
        fake_resp.__enter__.return_value.headers = {"ETag": '"e1"'}
        with mock.patch.object(github_client, "_open_cache_db", return_value=bad_conn), \
                mock.patch.object(github_client, "_evict_and_quarantine", return_value=good_conn) as m_ev, \
                mock.patch.object(github_client, "urlopen", return_value=fake_resp):
            assert github_client.gh_api("/repos/o/r", cache_db=db) == {"ok": True}
            m_ev.assert_called_once()

        # web_research: pinned HTTPS/HTTP connect + empty search + oversized stdin
        opener = web_research._pinned_opener("93.184.216.34", "example.com")
        https_handler = next(h for h in opener.handlers if type(h).__name__ == "_PinnedHTTPSHandler")
        http_handler = next(h for h in opener.handlers if type(h).__name__ == "_PinnedHTTPHandler")
        captured: list[type] = []
        with mock.patch.object(https_handler, "do_open", side_effect=lambda cls, _req: captured.append(cls)), \
                mock.patch.object(http_handler, "do_open", side_effect=lambda cls, _req: captured.append(cls)):
            https_handler.https_open(web_research.Request("https://example.com/"))
            http_handler.http_open(web_research.Request("http://example.com/"))
        fake_sock = mock.Mock()
        fake_ctx = mock.Mock()
        fake_ctx.wrap_socket.return_value = mock.Mock()
        with mock.patch.object(web_research.socket, "create_connection", return_value=fake_sock) as m_conn, \
                mock.patch.object(web_research.ssl, "create_default_context", return_value=fake_ctx):
            captured[0]("example.com", 443, context=fake_ctx).connect()
            captured[1]("example.com", 80).connect()
        assert m_conn.call_args_list[0][0][0] == ("93.184.216.34", 443)
        assert m_conn.call_args_list[1][0][0] == ("93.184.216.34", 80)
        fake_ctx.wrap_socket.assert_called_once_with(fake_sock, server_hostname="example.com")

        class _EmptyDDGS:
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                return False
            def text(self, *_a, **_kw):
                return []

        with mock.patch.object(web_research, "_require_ddgs", return_value=_EmptyDDGS), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as buf:
            ns_s = argparse.Namespace(query="nothing", max=3, region="wt-wt", json=False)
            assert web_research.cmd_search(ns_s) == 0
            assert "No results found." in buf.getvalue()

        big_stdin = mock.Mock(buffer=io.BytesIO(b"x" * (web_research.MAX_HTML_BYTES + 5)))
        with mock.patch.object(web_research, "_require_trafilatura", return_value=mock.Mock()), \
                mock.patch.object(sys, "stdin", big_stdin):
            ns_f = argparse.Namespace(html_file=None, stdin=True, urls=[], format="text", max_chars=100)
            try:
                web_research.cmd_fetch(ns_f)
                raise AssertionError("expected SystemExit")
            except SystemExit as exc:
                assert "exceeds" in str(exc)


def main() -> int:
    tests = (test_update_and_ext_select, test_cli_repo_ml_and_manager_clis, test_hooks_and_toml_edges, test_github_and_web_research_edges)
    for fn in tests:
        fn()
        print(f"ok {fn.__name__}")
    print(f"\nWave 7 edge tests passed ({len(tests)} suites).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
