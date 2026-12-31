#!/usr/bin/env python3
"""Offline tests for Wave 4: GitHub client (ETag 304, tarball fallback, traversal) and repo tree/read."""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic import github_client as gc  # noqa: E402
from agentic.repo_inspect import repo_read_file, repo_tree  # noqa: E402


class _FakeResp:
    def __init__(self, body: bytes, headers: dict | None = None) -> None:
        self._bio = io.BytesIO(body)
        self.headers = headers or {}

    def read(self, n: int = -1) -> bytes:
        return self._bio.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_parse_and_validation_negative_cases() -> None:
    assert gc.parse_repo("octo/hello") == ("octo", "hello")
    assert gc.parse_repo("https://github.com/octo/hello.git") == ("octo", "hello")
    for bad in ("nope", "../evil/repo", "octo/..", "octo/bad repo"):
        try:
            gc.parse_repo(bad)
            raise AssertionError(f"expected ValueError for {bad!r}")
        except ValueError:
            pass
    for bad_path in ("../secret", "a/../../b", "foo?bar=1", "a\\b"):
        try:
            gc.validate_raw_path(bad_path)
            raise AssertionError(f"expected ValueError for path {bad_path!r}")
        except ValueError:
            pass
    try:
        gc.gh_api("https://evil.example/repos/o/r")
        raise AssertionError("expected origin rejection")
    except ValueError:
        pass
    for bad_ref in ("-upload-pack", "a..b"):
        try:
            gc.assert_safe_ref(bad_ref)
            raise AssertionError(f"expected ValueError for ref {bad_ref!r}")
        except ValueError:
            pass
    try:
        gc._read_bounded(_FakeResp(b"0123456789abcdef"), 8, "cap-test")
        raise AssertionError("expected 413 GitHubError")
    except gc.GitHubError as exc:
        assert exc.status == 413


def test_etag_304_and_raw_sha_cache() -> None:
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "github.db"
        calls: list[dict] = []

        def fake_open(req, timeout=30):
            calls.append({"url": req.full_url, "inm": req.get_header("If-none-match")})
            if len(calls) == 1:
                return _FakeResp(b'{"name":"demo"}', {"ETag": '"etag-1"'})
            raise HTTPError(req.full_url, 304, "Not Modified", {}, io.BytesIO(b""))

        with patch.object(gc, "urlopen", side_effect=fake_open), patch.object(gc, "github_token", return_value="tok"):
            d1 = gc.gh_api("/repos/octo/demo", max_age_sec=0, cache_db=db)
            d2 = gc.gh_api("/repos/octo/demo", max_age_sec=0, cache_db=db)
            assert d1 == {"name": "demo"} and d2 == {"name": "demo"}
            assert calls[1]["inm"] == '"etag-1"'

        # Stale-cache fallback on HTTP 429 and URLError
        from urllib.error import URLError

        with patch.object(gc, "urlopen", side_effect=HTTPError("u", 429, "Rate", {}, io.BytesIO(b""))), patch.object(gc, "github_token", return_value=None):
            assert gc.gh_api("/repos/octo/demo", max_age_sec=0, cache_db=db) == {"name": "demo"}
        with patch.object(gc, "urlopen", side_effect=URLError("offline")), patch.object(gc, "github_token", return_value=None):
            assert gc.gh_api("/repos/octo/demo", max_age_sec=0, cache_db=db) == {"name": "demo"}

        sha = "a" * 40
        raw_calls = 0

        def fake_raw(req, timeout=30):
            nonlocal raw_calls
            raw_calls += 1
            return _FakeResp(b"hello world")

        with patch.object(gc, "urlopen", side_effect=fake_raw), patch.object(gc, "github_token", return_value=None):
            assert gc.gh_raw("octo", "demo", sha, "README.md", cache_db=db) == "hello world"
            assert gc.gh_raw("octo", "demo", sha, "README.md", cache_db=db) == "hello world"
            assert raw_calls == 1, f"expected immutable SHA cache hit, got {raw_calls}"
        gc.close_github_cache()


def test_tarball_fallback_and_repo_inspect() -> None:
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "github.db"
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            ti = tarfile.TarInfo("demo-sha/src/app.py")
            data = b"print(1)\n"
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
            d_ti = tarfile.TarInfo("demo-sha/src")
            d_ti.type = tarfile.DIRTYPE
            tf.addfile(d_ti)
        gz = buf.getvalue()
        sha = "b" * 40

        def fake_open(req, timeout=30):
            if "api.github.com" in req.full_url:
                raise HTTPError(req.full_url, 429, "Rate limited", {}, io.BytesIO(b""))
            if "codeload.github.com" in req.full_url:
                return _FakeResp(gz)
            if "raw.githubusercontent.com" in req.full_url:
                return _FakeResp(b"0123456789abcdef")
            raise AssertionError(f"unexpected URL {req.full_url}")

        with patch.object(gc, "urlopen", side_effect=fake_open), patch.object(gc, "github_token", return_value=None):
            tree = repo_tree("octo/demo", ref=sha, recursive=True, cache_db=db)
            assert tree["total"] == 2
            assert any(e["path"] == "src/app.py" for e in tree["entries"])
            part1 = repo_read_file("octo/demo", "README.md", ref=sha, offset=0, max_chars=6, cache_db=db)
            part2 = repo_read_file("octo/demo", "README.md", ref=sha, offset=6, max_chars=20, cache_db=db)
            assert part1["content"] == "012345" and part1["remaining"] == 10
            assert part2["content"] == "6789abcdef" and part2["remaining"] == 0

        # gh_tree falls back to tarball when API returns truncated: True
        sha_t = "c" * 40
        def fake_trunc(req, timeout=30):
            if "api.github.com" in req.full_url:
                return _FakeResp(b'{"truncated": true, "tree": []}')
            if "codeload.github.com" in req.full_url:
                return _FakeResp(gz)
            raise AssertionError(f"unexpected URL {req.full_url}")

        with patch.object(gc, "urlopen", side_effect=fake_trunc), patch.object(gc, "github_token", return_value=None):
            entries = gc.gh_tree("octo", "demo", sha_t, cache_db=db)
            assert any(e["path"] == "src/app.py" for e in entries)
        gc.close_github_cache()


def test_repo_cli_uninstalled_extension_guard() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = {**os.environ, "HOME": td, "USERPROFILE": td}
        r = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "repo", "tree", "octo/demo"],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r.returncode == 2 and "ext install repos" in r.stderr, (r.returncode, r.stderr)

        # cli_repo: mocked repo tree --json --no-ext-check and repo read missing file_path exit 2
        import argparse
        from agentic import cli_repo

        ns_tree = argparse.Namespace(action="tree", target="octo/demo", path="", ref="HEAD", recursive=False, limit=10, json=True, no_ext_check=True)
        buf = io.StringIO()
        with patch.object(cli_repo, "repo_tree", return_value={"repo": "octo/demo", "sha": "a" * 40, "path": "", "entries": [], "total": 0, "truncated": False}), patch("sys.stdout", buf):
            assert cli_repo.cmd_repo(ns_tree, home=Path(td)) == 0
        assert '"repo": "octo/demo"' in buf.getvalue()
        ns_read = argparse.Namespace(action="read", target="octo/demo", file_path="", ref="HEAD", offset=0, max_chars=100, json=False, no_ext_check=True)
        assert cli_repo.cmd_repo(ns_read, home=Path(td)) == 2


def main() -> None:
    test_parse_and_validation_negative_cases()
    test_etag_304_and_raw_sha_cache()
    test_tarball_fallback_and_repo_inspect()
    test_repo_cli_uninstalled_extension_guard()
    print("OK: 4 Wave 4 GitHub client & repo inspect tests passed")


if __name__ == "__main__":
    main()
