#!/usr/bin/env python3
"""Offline regression tests for agentic/repo_harden.py, CLI wiring, and 3-shell completions."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic import cli_commands, repo_harden  # noqa: E402


def _cp(stdout: str = "", stderr: str = "", rc: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=["stub"], returncode=rc, stdout=stdout, stderr=stderr)


def test_parse_github_repo_url() -> None:
    assert repo_harden.parse_github_repo_url("https://github.com/acme/demo.git") == "acme/demo"
    assert repo_harden.parse_github_repo_url("https://github.com/acme/demo/") == "acme/demo"
    assert repo_harden.parse_github_repo_url("git@github.com:acme/demo.git") == "acme/demo"
    assert repo_harden.parse_github_repo_url("https://gitlab.com/acme/demo.git") is None


def test_detect_current_repo() -> None:
    def runner(cmd, input_text=None, cwd=None):
        if cmd[0] == "git":
            return _cp(stdout="git@github.com:acme/widget.git\n")
        return _cp(rc=1)

    assert repo_harden.detect_current_repo(Path("/tmp"), runner=runner) == "acme/widget"


def test_harden_public_preserves_checks_and_warns_collabs() -> None:
    calls: list[tuple[list[str], str, dict | None]] = []

    def runner(cmd, input_text=None, cwd=None):
        path = next((a for a in cmd if a.startswith("repos/")), "")
        payload = json.loads(input_text) if input_text else None
        calls.append((cmd, path, payload))
        if path == "repos/acme/pub":
            if "-X" in cmd:
                return _cp("{}")
            return _cp(json.dumps({"default_branch": "main", "private": False, "archived": False, "size": 12}))
        if "/collaborators" in path:
            return _cp(json.dumps([{"login": "acme", "role_name": "admin"}, {"login": "bob", "role_name": "write"}]))
        if path.endswith("/protection"):
            if "-X" in cmd:
                return _cp("{}")
            return _cp(json.dumps({"required_status_checks": {"strict": True, "contexts": ["ci"]}}))
        if path.endswith("/actions/permissions/workflow"):
            return _cp("")
        return _cp(rc=1, stderr="unexpected")

    res = repo_harden.harden_repo("acme/pub", dry_run=False, gh_bin="gh", runner=runner)
    assert res["status"] == "ok", res
    assert res["extra_collaborators"] == ["bob:write"]
    prot_call = next(p for c, path, p in calls if path.endswith("/protection") and "-X" in c)
    assert prot_call["required_status_checks"] == {"strict": True, "contexts": ["ci"]}
    assert prot_call["enforce_admins"] is False
    assert prot_call["required_pull_request_reviews"]["require_last_push_approval"] is True
    patch_call = next(p for c, path, p in calls if path == "repos/acme/pub" and "-X" in c)
    assert patch_call["allow_auto_merge"] is False
    assert patch_call["security_and_analysis"]["secret_scanning"]["status"] == "enabled"


def test_harden_private_skips_secret_scanning_and_handles_plan_limit() -> None:
    calls: list[tuple[list[str], str, dict | None]] = []

    def runner(cmd, input_text=None, cwd=None):
        path = next((a for a in cmd if a.startswith("repos/")), "")
        payload = json.loads(input_text) if input_text else None
        calls.append((cmd, path, payload))
        if path == "repos/acme/priv":
            if "-X" in cmd:
                return _cp("{}")
            return _cp(json.dumps({"default_branch": "master", "private": True, "archived": False, "size": 5}))
        if "/collaborators" in path:
            return _cp(json.dumps([{"login": "acme", "role_name": "admin"}]))
        if path.endswith("/protection"):
            if "-X" in cmd:
                return _cp(rc=1, stderr="Upgrade to GitHub Pro to enable branch protection")
            return _cp(rc=1, stderr="HTTP 404")
        if path.endswith("/actions/permissions/workflow"):
            return _cp("")
        return _cp(rc=1)

    res = repo_harden.harden_repo("acme/priv", dry_run=False, gh_bin="gh", runner=runner)
    assert res["status"] == "ok", res
    assert res["protection"] == "skipped (plan)"
    patch_call = next(p for c, path, p in calls if path == "repos/acme/priv" and "-X" in c)
    assert "security_and_analysis" not in patch_call

    # Dry-run sends zero mutating requests
    calls.clear()
    dry = repo_harden.harden_repo("acme/priv", dry_run=True, gh_bin="gh", runner=runner)
    assert dry["status"] == "dry-run"
    assert not any("-X" in c for c, _, _ in calls)


def test_cli_help_json_and_completion_parity() -> None:
    r = subprocess.run(
        [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "harden-repo", "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--dry-run" in r.stdout and "--visibility" in r.stdout and "--all" in r.stdout

    buf = io.StringIO()
    fake = {"repo": "acme/demo", "branch": "main", "private": False, "status": "dry-run", "protection": "would-apply", "actions": "would-apply", "repo_settings": "would-apply", "extra_collaborators": []}
    with mock.patch("agentic.repo_harden.harden_repo", return_value=fake), mock.patch("sys.stdout", buf):
        rc = cli_commands.cmd_harden_repo(types.SimpleNamespace(repo="acme/demo", all=False, visibility="all", dry_run=True, json=True))
    assert rc == 0 and json.loads(buf.getvalue())[0]["repo"] == "acme/demo"

    for rel in ("completions/_agentic-context", "completions/agentic-context.bash", "completions/agentic-context-completer.ps1"):
        txt = (REPO / rel).read_text(encoding="utf-8")
        assert "harden-repo" in txt and "--dry-run" in txt and "--visibility" in txt, rel


def test_pagination_403_encoding_and_validation() -> None:
    # Concatenated JSON arrays from `gh api --paginate`
    page1 = json.dumps([{"full_name": "acme/r1", "private": False, "archived": False}])
    page2 = json.dumps([{"full_name": "acme/r2", "private": True, "archived": False}])
    repos = repo_harden.list_owned_repos("all", gh_bin="gh", runner=lambda cmd, input_text=None, cwd=None: _cp(stdout=page1 + "\n" + page2))
    assert repos == ["acme/r1", "acme/r2"], repos

    # Invalid repo name rejected before any API call
    bad = repo_harden.harden_repo("../etc/passwd", gh_bin="gh", runner=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not call")))
    assert bad["status"] == "error"

    # Generic 403 (auth/admin denial) must NOT be treated as plan skip; slash branch is URL-encoded
    seen_paths: list[str] = []

    def runner(cmd, input_text=None, cwd=None):
        path = next((a for a in cmd if a.startswith("repos/")), "")
        seen_paths.append(path)
        if path == "repos/acme/slash":
            return _cp("{}") if "-X" in cmd else _cp(json.dumps({"default_branch": "release/v1", "private": False, "archived": False, "size": 3}))
        if "/collaborators" in path:
            return _cp("[]")
        if "/protection" in path:
            return _cp(rc=1, stderr="HTTP 403: Must have admin rights to Repository.")
        return _cp("")

    res = repo_harden.harden_repo("acme/slash", dry_run=False, gh_bin="gh", runner=runner)
    assert res["status"] == "partial" and res["protection"].startswith("error:"), res
    assert any("branches/release%2Fv1/protection" in p for p in seen_paths), seen_paths


def main() -> None:
    test_parse_github_repo_url()
    test_detect_current_repo()
    test_harden_public_preserves_checks_and_warns_collabs()
    test_harden_private_skips_secret_scanning_and_handles_plan_limit()
    test_pagination_403_encoding_and_validation()
    test_cli_help_json_and_completion_parity()
    print("test_harden_repo: ok (6 tests)")


if __name__ == "__main__":
    main()
