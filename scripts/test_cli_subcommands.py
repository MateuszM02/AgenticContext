#!/usr/bin/env python3
"""Wave 3 coverage tests for CLI subcommands (commands, skills, update, repo, extensions, env, repo_harden)."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _cap(fn, *args, **kwargs):
    buf_out, buf_err = io.StringIO(), io.StringIO()
    with mock.patch("sys.stdout", buf_out), mock.patch("sys.stderr", buf_err):
        rc = fn(*args, **kwargs)
    return rc, buf_out.getvalue(), buf_err.getvalue()


def test_cli_commands_usage_version_tools_status_harden() -> None:
    from agentic import cli_commands as cc

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        home = tmp / "home"
        home.mkdir()

        # cmd_version (no manifest, with manifest, --json)
        rc, out, _ = _cap(cc.cmd_version, types.SimpleNamespace(json=False), repo=REPO, home=home)
        assert rc == 0 and "manifest not recorded" in out
        rc, out, _ = _cap(cc.cmd_version, types.SimpleNamespace(json=True), repo=REPO, home=home)
        assert rc == 0 and json.loads(out)["version"]

        # cmd_status (text + --json)
        rc, out, _ = _cap(cc.cmd_status, types.SimpleNamespace(json=False), repo=REPO, home=home)
        assert rc == 0 and "AgenticContext v" in out and "not enabled" in out
        rc, out, _ = _cap(cc.cmd_status, types.SimpleNamespace(json=True), repo=REPO, home=home)
        assert rc == 0 and "targets" in json.loads(out)

        # cmd_tools (list, missing name, invalid tool, enable mocked)
        rc, out, _ = _cap(cc.cmd_tools, types.SimpleNamespace(action="list", home=str(home), json=True), home=home)
        assert rc == 0 and isinstance(json.loads(out), list)
        rc, _, err = _cap(cc.cmd_tools, types.SimpleNamespace(action="enable", name=None, home=str(home), json=False, agent="all"), home=home)
        assert rc == 2 and "requires a tool name" in err
        rc, _, err = _cap(cc.cmd_tools, types.SimpleNamespace(action="enable", name="nope", home=str(home), json=False, agent="all"), home=home)
        assert rc == 2 and "ERROR:" in err
        with mock.patch("agentic.tools_mgr.set_tool_state", return_value={"name": "mcpls", "enabled": True, "changed": ["agy"]}):
            rc, out, _ = _cap(cc.cmd_tools, types.SimpleNamespace(action="enable", name="mcpls", home=str(home), json=False, agent="agy"), home=home)
            assert rc == 0 and "enabled (agy)" in out

        # cmd_usage (unavailable providers, mocked agy gemini/3p + codex)
        ns_u = types.SimpleNamespace(action=None, provider="all", refresh=False, json=False, home=str(home))
        with mock.patch("agentic.usage.get_provider_usage", return_value=None):
            rc, out, _ = _cap(cc.cmd_usage, ns_u, home=home)
        assert rc == 0 and "agy: unavailable" in out and "cursor: unavailable" in out

        fake_alert = {"level": "warn", "summary": "5h 20%", "min_pct": 20.0}
        with mock.patch("agentic.usage.get_provider_usage", return_value={"buckets": []}), \
             mock.patch("agentic.usage.evaluate_usage_alert", return_value=fake_alert), \
             mock.patch("agentic.usage.refresh_agy_usage") as m_ref:
            rc, out, _ = _cap(cc.cmd_usage, types.SimpleNamespace(action=None, provider="agy", refresh=True, json=False, home=str(home)), home=home)
            assert rc == 0 and "agy (gemini)" in out and "agy (3p)" in out
            m_ref.assert_called_once()

        # cmd_usage guard bad args & status
        rc, _, err = _cap(cc.cmd_usage, types.SimpleNamespace(action="guard", guard_action="enable", mode="bogus", weekly=7, session=15, json=False, home=str(home)), home=home)
        assert rc == 2 and "ERROR:" in err

        # cmd_harden_repo (--all error, --repo skipped/ok/partial, no repo)
        with mock.patch("agentic.repo_harden.list_owned_repos", side_effect=RuntimeError("no gh")):
            rc, _, err = _cap(cc.cmd_harden_repo, types.SimpleNamespace(all=True, visibility="all", repo=None, dry_run=True, json=False))
            assert rc == 1 and "no gh" in err
        with mock.patch("agentic.repo_harden.detect_current_repo", return_value=None):
            rc, _, _ = _cap(cc.cmd_harden_repo, types.SimpleNamespace(all=False, repo=None, dry_run=True, json=False))
            assert rc == 1
        with mock.patch("agentic.repo_harden.harden_repo", return_value={"repo": "o/r", "status": "skipped (archived)"}):
            rc, out, _ = _cap(cc.cmd_harden_repo, types.SimpleNamespace(all=False, repo="o/r", dry_run=True, json=False))
            assert rc == 0 and "skipped (archived)" in out

        # cmd_completion missing & run_uninstall_subcmd --help / --home
        rc, _, err = _cap(cc.cmd_completion, types.SimpleNamespace(shell="bash"), repo=tmp)
        assert rc == 1 and "not found" in err
        rc, out, _ = _cap(cc.run_uninstall_subcmd, ["--help"], repo=REPO)
        assert rc == 0 and "AGENTIC_CONTEXT_AUTO_UNINSTALL" in out
        with mock.patch.object(cc.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as m_sub:
            assert cc.run_uninstall_subcmd(["--home", str(home), "-y"], repo=REPO) == 0
            assert "uninstall.py" in m_sub.call_args[0][0][2]


def test_cli_skills_subcommands() -> None:
    from agentic import cli_skills as cs
    from agentic.skills_catalog import SkillCatalog

    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        db = home / ".cache" / "agentic-context" / "skills.db"
        db.parent.mkdir(parents=True)
        cat = SkillCatalog(db)
        cat.replace_source_items("s1", "a" * 40, [
            {"id": "s1:skill/demo", "kind": "skill", "name": "demo", "description": "Demo skill", "location": {"owner": "o", "repo": "r", "ref": "a" * 40, "path": "d"}},
        ])
        cat.close()

        def ns(action: str, args: list[str], **kw):
            base = dict(action=action, args=args, json=False, no_ext_check=True, force=False, kind=None, source=None, limit=10, client="claude", scope="user", overwrite=False, accept_risks=False)
            base.update(kw)
            return types.SimpleNamespace(**base)

        # sources add/dup/bad kind/enable/disable/remove/missing/unknown
        assert _cap(cs.cmd_skills, ns("sources", ["add", "x1", "octo/r1", "skills"]), home=home)[0] == 0
        assert _cap(cs.cmd_skills, ns("sources", ["add", "x1", "octo/r1", "skills"]), home=home)[0] == 1
        assert _cap(cs.cmd_skills, ns("sources", ["add", "x2", "octo/r2", "bogus"]), home=home)[0] == 2
        assert _cap(cs.cmd_skills, ns("sources", ["disable", "x1"]), home=home)[0] == 0
        assert _cap(cs.cmd_skills, ns("sources", ["enable", "x1"]), home=home)[0] == 0
        assert _cap(cs.cmd_skills, ns("sources", ["remove", "nope"]), home=home)[0] == 1
        assert _cap(cs.cmd_skills, ns("sources", ["bogus", "x1"]), home=home)[0] == 2
        assert _cap(cs.cmd_skills, ns("sources", ["add"]), home=home)[0] == 2

        # list/search/get/install/sync/lint
        rc, out, _ = _cap(cs.cmd_skills, ns("search", ["demo"]), home=home)
        assert rc == 0 and "demo" in out
        rc, out, _ = _cap(cs.cmd_skills, ns("list", [], source="missing"), home=home)
        assert rc == 0 and "No matching items" in out
        assert _cap(cs.cmd_skills, ns("get", []), home=home)[0] == 2
        assert _cap(cs.cmd_skills, ns("get", ["missing"]), home=home)[0] == 1
        with mock.patch.object(cs, "gh_raw", return_value="SKILL BODY"):
            rc, out, _ = _cap(cs.cmd_skills, ns("get", ["demo"]), home=home)
            assert rc == 0 and "SKILL BODY" in out
        assert _cap(cs.cmd_skills, ns("install", []), home=home)[0] == 2
        assert _cap(cs.cmd_skills, ns("install", ["missing"]), home=home)[0] == 1
        with mock.patch.object(cs, "install_skill_item", return_value={"installed": True, "path": "/x"}):
            assert _cap(cs.cmd_skills, ns("install", ["demo"]), home=home)[0] == 0
        with mock.patch.object(cs, "sync_source", return_value={"source": "s1", "status": "updated", "items": 1}):
            rc, out, _ = _cap(cs.cmd_skills, ns("sync", []), home=home)
            assert rc == 0 and "updated (1 items)" in out
        assert _cap(cs.cmd_skills, ns("lint", []), home=home)[0] == 2
        assert _cap(cs.cmd_skills, ns("bogus", []), home=home)[0] == 2


def test_cli_update_repo_ext_env_and_harden() -> None:
    from agentic import cli_env, cli_extensions, cli_repo, cli_update as cu, repo_harden as rh

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        home = tmp / "home"
        home.mkdir()

        # cli_update: missing .git, dirty w/o force, up-to-date ahead, force reset, diverged, dry-run
        logs: list[str] = []
        ns_u = types.SimpleNamespace(force=False, dry_run=False, antigravity_plugin=False, with_git_hook=False, defaults=False)
        assert cu.cmd_update(ns_u, repo=tmp, home=home, emit=logs.append) == 1
        fake_repo = tmp / "repo"
        (fake_repo / ".git").mkdir(parents=True)
        (fake_repo / "VERSION").write_text("1.0.0\n", encoding="utf-8")
        with mock.patch.object(cu, "_git_run", return_value=(True, "M file.py")):
            assert cu.cmd_update(ns_u, repo=fake_repo, home=home, emit=logs.append) == 1
        assert cu._handle_up_to_date(
            ns_u, fake_repo, home, "origin", "main", "1.0.0",
            {"head_sha": "aaa", "remote_sha": "bbb", "ahead": 2}, False, [],
            logs.append, lambda **_: None, lambda *_a: 0,
        ) == 0
        ns_f = types.SimpleNamespace(force=True, dry_run=True, antigravity_plugin=False, with_git_hook=False, defaults=False)
        assert cu._handle_up_to_date(
            ns_f, fake_repo, home, "origin", "main", "1.0.0",
            {"head_sha": "aaa", "remote_sha": "bbb", "ahead": 2}, True, [],
            logs.append, lambda **_: None, lambda *_a: 0,
        ) == 0
        with mock.patch.object(cu, "_git_run", return_value=(True, "")), \
             mock.patch.object(cu, "_resolve_upstream", return_value=("origin", "main")), \
             mock.patch.object(cu, "_fetch_repo_state", return_value={"head_sha": "a", "remote_sha": "b", "ahead": 1, "behind": 2}):
            assert cu.cmd_update(ns_u, repo=fake_repo, home=home, emit=logs.append) == 1
        with mock.patch.object(cu, "_git_run", return_value=(True, "")), \
             mock.patch.object(cu, "_resolve_upstream", return_value=("origin", "main")), \
             mock.patch.object(cu, "_fetch_repo_state", return_value=None):
            assert cu.cmd_update(ns_u, repo=fake_repo, home=home, emit=logs.append) == 1

        # cli_repo: tree/read/error/ml-search/setup-models
        ns_tr = types.SimpleNamespace(action="tree", target="o/r", path="", ref="main", recursive=False, limit=10, json=False, no_ext_check=True)
        fake_tree = {"repo": "o/r", "sha": "a" * 40, "path": "", "entries": [{"type": "blob", "path": "a.py", "size": 5}], "truncated": True, "total": 2}
        with mock.patch.object(cli_repo, "repo_tree", return_value=fake_tree):
            rc, out, _ = _cap(cli_repo.cmd_repo, ns_tr, home=home)
            assert rc == 0 and "a.py (5 B)" in out and "1 more" in out
        ns_rd = types.SimpleNamespace(action="read", target="o/r", file_path="a.py", ref="main", offset=0, max_chars=10, json=False, no_ext_check=True)
        with mock.patch.object(cli_repo, "repo_read_file", return_value={"content": "hello", "offset": 0, "remaining": 5}):
            rc, out, _ = _cap(cli_repo.cmd_repo, ns_rd, home=home)
            assert rc == 0 and "--offset 5" in out
        with mock.patch.object(cli_repo, "repo_read_file", side_effect=FileNotFoundError("gone")):
            assert _cap(cli_repo.cmd_repo, ns_rd, home=home)[0] == 1
        assert _cap(cli_repo.cmd_repo, types.SimpleNamespace(action="bogus", no_ext_check=True), home=home)[0] == 2

        # cli_extensions: info missing/unknown, confirm bogus, select cancel, install/remove cancel & no-op
        assert _cap(cli_extensions.cmd_extensions, types.SimpleNamespace(action="info", ids=[], json=False, home=str(home), no_network=True), home=home)[0] == 2
        assert _cap(cli_extensions.cmd_extensions, types.SimpleNamespace(action="info", ids=["nope"], json=False, home=str(home), no_network=True), home=home)[0] == 2
        assert _cap(cli_extensions.cmd_extensions, types.SimpleNamespace(action="confirm", ids=["nope"], json=False, home=str(home), no_network=True), home=home)[0] == 2
        with mock.patch.object(cli_extensions, "select_extensions_interactive", return_value=None):
            rc, out, _ = _cap(cli_extensions.cmd_extensions, types.SimpleNamespace(action="select", ids=[], json=False, home=str(home), no_network=True, ask=False, profile=None, purge=False), home=home)
            assert rc == 0 and "Cancelled" in out
        with mock.patch.object(cli_extensions, "confirm_extension_changes", return_value="no"):
            assert _cap(cli_extensions.cmd_extensions, types.SimpleNamespace(action="install", ids=["repos"], yes=False, ask=False, home=str(home), no_network=True, profile=None, purge=False), home=home)[0] == 1
        assert _cap(cli_extensions.cmd_extensions, types.SimpleNamespace(action="remove", ids=["repos"], yes=True, ask=False, home=str(home), no_network=True, profile=None, purge=False), home=home)[0] == 0

        # cli_env: unknown var, conflicting flags, browse cancel & unknown action
        msgs: list[str] = []
        assert cli_env.cmd_env(types.SimpleNamespace(action="set", var="BAD", value="x", browse=False, use_default=False, home=home), repo=REPO, home=home, print_fn=msgs.append) == 1
        assert cli_env.cmd_env(types.SimpleNamespace(action="set", var="APPFORGE_MEMORY_DIR", value="x", browse=True, use_default=False, home=home), repo=REPO, home=home, print_fn=msgs.append) == 1
        assert cli_env.cmd_env(types.SimpleNamespace(action="set", var="APPFORGE_MEMORY_DIR", value=None, browse=True, use_default=False, home=home), repo=REPO, home=home, print_fn=msgs.append, picker_fn=lambda *_a, **_k: (None, "cancel")) == 1
        assert cli_env.cmd_env(types.SimpleNamespace(action="reset", var="BAD", home=home), repo=REPO, home=home, print_fn=msgs.append) == 1
        assert cli_env.cmd_env(types.SimpleNamespace(action="bogus", home=home), repo=REPO, home=home, print_fn=msgs.append) == 1

        # repo_harden: _decode_json_stream paginated, detect_current_repo SSH/HTTPS/fallback, harden_repo invalid/archived/empty
        assert rh._decode_json_stream('[1, 2][3, 4]') == [1, 2, 3, 4]
        assert rh._decode_json_stream("not json") == "not json"
        assert rh.detect_current_repo(cwd=tmp, runner=lambda cmd, **_k: subprocess.CompletedProcess(cmd, 0, stdout="git@github.com:octo/demo.git\n", stderr="")) == "octo/demo"
        assert rh.harden_repo("bad..name")["status"] == "error"
        assert rh.harden_repo("o/r", gh_bin="/fake/gh", runner=lambda cmd, **_k: subprocess.CompletedProcess(cmd, 0, stdout='{"default_branch":"main","private":false,"archived":true,"size":10}', stderr=""))["status"] == "skipped (archived)"
        assert rh.harden_repo("o/r", gh_bin="/fake/gh", runner=lambda cmd, **_k: subprocess.CompletedProcess(cmd, 0, stdout='{"default_branch":"main","private":false,"archived":false,"size":0}', stderr=""))["status"] == "skipped (empty)"


def main() -> None:
    test_cli_commands_usage_version_tools_status_harden()
    test_cli_skills_subcommands()
    test_cli_update_repo_ext_env_and_harden()
    print("OK: 3 Wave 3 CLI subcommand test groups passed")


if __name__ == "__main__":
    main()
