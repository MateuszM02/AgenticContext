#!/usr/bin/env python3
"""Wave 2 coverage tests for web_research, github_client, skills_catalog, and mcp_server."""
from __future__ import annotations

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError, URLError

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO / "scripts"))


class _FakeResp:
    def __init__(self, data: bytes, headers: dict | None = None) -> None:
        self._buf = io.BytesIO(data)
        self.headers = _FakeHeaders(headers or {})

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


class _FakeHeaders(dict):
    def get_content_charset(self) -> str | None:
        return self.get("charset")


def test_web_research_ssrf_fetch_and_cli() -> None:
    import web_research as wr

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        assert wr._resolve_public_ip("http:///nohost")[1] == "missing hostname"
        assert "metadata" in (wr._resolve_public_ip("http://metadata.google.internal/")[1] or "")
        assert "refusing" in (wr._resolve_public_ip("http://127.0.0.1/")[1] or "")
        assert "refusing" in (wr._resolve_public_ip("http://[2002:7f00:1::]/")[1] or "")
        assert wr._resolve_public_ip("http://93.184.216.34/")[0] == "93.184.216.34"

        with mock.patch.object(wr.socket, "getaddrinfo", side_effect=socket.gaierror("nx")):
            assert "could not resolve" in (wr._resolve_public_ip("http://nope.test/")[1] or "")
        with mock.patch.object(wr.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 80)), (2, 1, 6, "", ("10.0.0.1", 80))]):
            assert "refusing" in (wr._resolve_public_ip("http://mixed.test/")[1] or "")
        with mock.patch.object(wr.socket, "getaddrinfo", return_value=[]):
            assert "could not resolve" in (wr._resolve_public_ip("http://empty.test/")[1] or "")

        # _pinned_opener constructs an opener cleanly
        op = wr._pinned_opener("93.184.216.34", "example.com")
        assert op is not None
        assert wr._NoRedirectHandler().redirect_request(None, None, 302, "Found", {}, "http://x") is None

        # _fetch_html_safe: bad scheme, unknown charset fallback, body limit, redirect cap, URLError
        assert "unsupported URL scheme" in (wr._fetch_html_safe("ftp://example.com/a", 5)[1] or "")
        with mock.patch.object(wr, "_resolve_public_ip", return_value=("93.184.216.34", None)), \
             mock.patch.object(wr, "_pinned_opener") as m_op:
            m_op.return_value.open.return_value = _FakeResp(b"<p>ok</p>", {"charset": "no-such-encoding"})
            html, err = wr._fetch_html_safe("https://example.com/", 5)
            assert html == "<p>ok</p>" and err is None

            m_op.return_value.open.return_value = _FakeResp(b"x" * 20)
            with mock.patch.object(wr, "MAX_HTML_BYTES", 8):
                assert "exceeds" in (wr._fetch_html_safe("https://example.com/", 5)[1] or "")

            def _redir(req, timeout=5):
                raise HTTPError(req.full_url, 302, "Found", {"Location": "https://example.com/next"}, io.BytesIO(b""))

            m_op.return_value.open.side_effect = _redir
            assert "too many redirects" in (wr._fetch_html_safe("https://example.com/r", 5, max_redirects=1)[1] or "")

            def _redir_noloc(req, timeout=5):
                raise HTTPError(req.full_url, 302, "Found", {}, io.BytesIO(b""))

            m_op.return_value.open.side_effect = _redir_noloc
            assert "missing Location" in (wr._fetch_html_safe("https://example.com/r", 5)[1] or "")

            def _http404(req, timeout=5):
                raise HTTPError(req.full_url, 404, "Not Found", {}, io.BytesIO(b""))

            m_op.return_value.open.side_effect = _http404
            assert "HTTP 404" in (wr._fetch_html_safe("https://example.com/404", 5)[1] or "")

            m_op.return_value.open.side_effect = URLError("down")
            assert "failed to download" in (wr._fetch_html_safe("https://example.com/e", 5)[1] or "")

        # _fetch_one, cache put/get, _print_fetch_text, cmd_fetch (--html-file / --stdin / URLs)
        stub_traf = types.SimpleNamespace(
            extract=lambda _h, **kw: ("# Title\nBody" if kw.get("output_format") == "markdown" else json.dumps({"title": "T", "text": "Hello", "author": "A", "date": "2027-01-01"})),
            fetch_url=lambda _u, config=None: "<p>Priv</p>",
        )
        with mock.patch.object(wr, "CACHE_DIR", tmp / "cache"), mock.patch.object(wr, "_fetch_html_safe", return_value=("<p>Hello</p>", None)), mock.patch.object(wr, "_check_public_host", return_value=None):
            rec = wr._fetch_one("https://example.com/p", "markdown", 0, 5, True, stub_traf)
            assert rec["text"] == "# Title\nBody"
            assert wr._cache_get("https://example.com/p|markdown|0") is not None
            assert wr._fetch_one("ftp://bad", "text", 0, 5, False, stub_traf).get("error")
            assert wr._fetch_one("https://example.com/priv", "text", 0, 5, False, stub_traf, allow_private=True)["text"] == "Hello"

        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            wr._print_fetch_text({"url": "https://e.com", "error": "boom"})
            wr._print_fetch_text({"url": "https://e.com", "title": "T", "author": "A", "date": "D", "text": "Hi"})
        assert "ERROR: boom" in buf.getvalue() and "T ===" in buf.getvalue()

        hp = tmp / "page.html"
        hp.write_text("<p>Local</p>", encoding="utf-8")
        ns = types.SimpleNamespace(html_file=str(hp), stdin=False, urls=[], format="json", max_chars=0, timeout=5, no_cache=True, allow_private=False)
        buf2 = io.StringIO()
        with mock.patch.object(wr, "_require_trafilatura", return_value=stub_traf), mock.patch("sys.stdout", buf2):
            assert wr.cmd_fetch(ns) == 0
        assert json.loads(buf2.getvalue())["text"] == "Hello"

        ns_url = types.SimpleNamespace(html_file=None, stdin=False, urls=["https://a.test", "https://b.test"], format="text", max_chars=0, timeout=5, no_cache=True, allow_private=False)
        buf3 = io.StringIO()
        with mock.patch.object(wr, "_require_trafilatura", return_value=stub_traf), mock.patch.object(wr, "_fetch_one", return_value={"url": "https://a.test", "error": "fail"}), mock.patch("sys.stdout", buf3):
            assert wr.cmd_fetch(ns_url) == 1


def test_github_client_tokens_cache_and_tree() -> None:
    from agentic import github_client as gc

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        db = tmp / "github.db"
        gc.reset_token_cache()
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "tok_env"}, clear=False):
            assert gc.github_token() == "tok_env"
        gc.reset_token_cache()
        clean = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN")}
        with mock.patch.dict(os.environ, clean, clear=True), \
             mock.patch.object(gc, "_gh_candidates", return_value=["/fake/gh"]), \
             mock.patch.object(gc.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout="tok_gh\n")):
            assert gc.github_token() == "tok_gh"
        gc.reset_token_cache()

        assert gc._gh_candidates() is not None
        sha = "a" * 40
        with mock.patch.object(gc.shutil, "which", return_value="/usr/bin/git"), \
             mock.patch.object(gc.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=f"{sha}\trefs/heads/main\n")):
            assert gc._ls_remote("octo", "demo", "main") == sha
        with mock.patch.object(gc.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 1)):
            assert gc._ls_remote("octo", "demo", "main") is None

        # _open_cache_db & _evict_and_quarantine recovery
        db.write_bytes(b"corrupt sqlite bytes")
        conn = gc._open_cache_db(db)
        assert conn is not None
        conn2 = gc._evict_and_quarantine(db)
        assert conn2 is not None
        assert list(tmp.glob("github.db.corrupt.*"))

        # gh_tree handles 404 raising GitHubError and truncated fallback to _tarball_tree
        with mock.patch.object(gc, "gh_api", side_effect=gc.GitHubError("404", 404)):
            try:
                gc.gh_tree("octo", "demo", sha, cache_db=db)
                raise AssertionError("expected GitHubError")
            except gc.GitHubError as exc:
                assert exc.status == 404
        with mock.patch.object(gc, "gh_api", return_value={"truncated": True, "tree": []}), \
             mock.patch.object(gc, "_tarball_tree", return_value=[{"path": "a.py", "type": "blob"}]):
            assert gc.gh_tree("octo", "demo", sha, cache_db=db) == [{"path": "a.py", "type": "blob"}]
        # Second call served from cache
        with mock.patch.object(gc, "gh_api", side_effect=AssertionError("should hit cache")):
            assert gc.gh_tree("octo", "demo", sha, cache_db=db) == [{"path": "a.py", "type": "blob"}]
        gc.close_github_cache()


def test_skills_catalog_sync_installer_lint_and_mcp() -> None:
    from agentic import mcp_server as ms
    from agentic.skills_catalog import SkillCatalog, installer as si, lint as sl, sync as sc

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        home = tmp / "home"
        cfg_p = sc.sources_config_path(home)
        cfg_p.parent.mkdir(parents=True)
        cfg_p.write_text("{corrupt json", encoding="utf-8")
        assert len(sc.load_sources_config(home)["sources"]) == 2
        assert sc._first_paragraph("---\nname: x\n---\n\n# Heading\n\nFirst   para.\n") == "First para."

        # _skills_under duplicate ID hash disambiguation
        tree = [{"type": "blob", "path": "a/SKILL.md"}, {"type": "blob", "path": "b/SKILL.md"}]
        md = "---\nname: dup\ndescription: Same name.\n---\nBody\n"
        with mock.patch.object(sc, "gh_raw", return_value=md):
            items = sc._skills_under({"key": "s"}, "o", "r", "f" * 40, tree, "", None, "s:", {}, None)
        assert len(items) == 2 and items[0]["id"] != items[1]["id"]

        # sync_community_catalog success (dict wrapper + dup ID) and failure
        cat = SkillCatalog(tmp / "skills.db")
        payload = json.dumps({
            "skills": [
                {"name": "alpha", "repo": "https://github.com/octo/alpha", "description": "Alpha skill"},
                {"name": "alpha", "repo": "https://github.com/octo/beta", "description": "Beta skill"},
                {"name": ""},
            ]
        }).encode("utf-8")
        with mock.patch.object(sc, "urlopen", return_value=_FakeResp(payload)):
            rep = sc.sync_community_catalog(cat, url="https://example.test/cat.json")
        assert rep["status"] == "updated" and rep["items"] == 2
        assert len(cat.search("alpha", sources=["community"], kind="skill")) == 2
        assert cat.search("alpha", sources=[]) == []
        with mock.patch.object(sc, "urlopen", side_effect=OSError("offline")):
            rep_f = sc.sync_community_catalog(cat, url="https://example.test/cat.json")
        assert rep_f["status"] == "failed"

        # installer: plugin instructions, missing SKILL.md, rollback on rename failure
        plug = {"id": "p", "kind": "plugin", "name": "demo", "location": {"owner": "o", "repo": "r"}}
        res_p = si.install_skill_item(plug, client="claude", home=home)
        assert res_p["installed"] is False and "/plugin install" in res_p["instructions"]
        sk_item = {"id": "s", "kind": "skill", "name": "sk", "location": {"owner": "o", "repo": "r", "ref": "a" * 40, "path": "sk"}}
        try:
            si.install_skill_item(sk_item, client="claude", home=home, tree_fn=lambda _: ("a" * 40, []), raw_text_fn=lambda *_: None)
            raise AssertionError("expected FileNotFoundError")
        except FileNotFoundError:
            pass
        dest = si.resolve_skill_dir("claude", home=home) / "sk"
        dest.mkdir(parents=True)
        (dest / "SKILL.md").write_text("old", encoding="utf-8")
        t_tmp = dest.parent / ".sk.tmp-x"
        t_bak = dest.parent / ".sk.bak-x"
        t_tmp.mkdir()
        (t_tmp / "SKILL.md").write_text("new", encoding="utf-8")
        orig_rename = Path.rename

        def _fail_tmp(self, target):
            if self == t_tmp:
                raise OSError("rename fail")
            return orig_rename(self, target)

        with mock.patch.object(Path, "rename", _fail_tmp):
            try:
                si._swap_staged_dir(dest.parent, dest, t_tmp, t_bak, "sk")
                raise AssertionError("expected OSError")
            except OSError:
                pass
        assert (dest / "SKILL.md").read_text(encoding="utf-8") == "old"

        # lint flags + missing file error
        l_bad = sl.lint_skill_text("---\n---\n")
        assert l_bad["score"] < 50 and l_bad["problems"]
        l_long = sl.lint_skill_text("---\nname: x\ndescription: " + "a" * 310 + "\n---\nBody\n")
        assert any("300 chars" in w for w in l_long["warnings"])
        try:
            sl.lint_skill_path(tmp / "nope-dir", use_skillspector=False)
            raise AssertionError("expected FileNotFoundError")
        except FileNotFoundError:
            pass

        # mcp_server: _skills_tools + framed Content-Length invalid/EOF
        ms_cat_p = ms._skill_catalog_path(home)
        ms_cat_p.parent.mkdir(parents=True, exist_ok=True)
        ms_cat = SkillCatalog(ms_cat_p)
        ms_cat.replace_source_items("s1", "a" * 40, [{"id": "s1:skill/demo", "kind": "skill", "name": "demo", "description": "Demo desc", "location": {"owner": "o", "repo": "r", "ref": "a" * 40, "path": "d"}}])
        ms_cat.close()
        sk_tools = {d["name"]: fn for d, fn in ms._skills_tools()}
        assert len(sk_tools["skill_search"]({"query": "demo", "source": "s1"}, home)) == 1
        with mock.patch("agentic.github_client.gh_raw", return_value="CONTENT"):
            assert sk_tools["skill_get"]({"id": "demo"}, home)["content"] == "CONTENT"
        assert "sources" in sk_tools["skill_sources"]({}, home)
        with mock.patch("agentic.skills_catalog.load_sources_config", return_value={"sources": [{"key": "s1"}], "community": True}), \
             mock.patch("agentic.skills_catalog.sync_source", return_value={"status": "unchanged"}), \
             mock.patch("agentic.skills_catalog.sync.sync_community_catalog", return_value={"status": "updated"}):
            assert len(sk_tools["skills_sync"]({"force": True}, home)) == 2
        with mock.patch("agentic.skills_catalog.install_skill_item", return_value={"installed": True}):
            assert sk_tools["skill_install"]({"id": "demo"}, home)["installed"] is True

        assert ms._read_message(io.BytesIO(b"")) == (None, False)
        try:
            ms._read_message(io.BytesIO(b"Content-Length: -5\r\n\r\n"))
            raise AssertionError("expected _FramedParseError")
        except ms._FramedParseError as exc:
            assert exc.framed is True
        cat.close()


def main() -> None:
    test_web_research_ssrf_fetch_and_cli()
    test_github_client_tokens_cache_and_tree()
    test_skills_catalog_sync_installer_lint_and_mcp()
    print("OK: 3 Wave 2 network/catalog/MCP test groups passed")


if __name__ == "__main__":
    main()
