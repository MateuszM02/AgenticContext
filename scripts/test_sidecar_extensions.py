#!/usr/bin/env python3
"""Offline tests for Wave 6: sidecar tar/SHA guards, stealth-browser guards, ml-repo-search profiles, CLI checks."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.extensions.sidecar import (  # noqa: E402
    load_upstream_manifest,
    safe_extract_tar_gz,
    verify_sha256,
)


def _make_tar_gz(entries: list[tuple[str, bytes, str]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data, kind in entries:
            ti = tarfile.TarInfo(name)
            if kind == "symlink":
                ti.type = tarfile.SYMTYPE
                ti.linkname = "/etc/passwd"
                tf.addfile(ti)
            elif kind == "hardlink":
                ti.type = tarfile.LNKTYPE
                ti.linkname = "top-1/a.txt"
                tf.addfile(ti)
            elif kind == "dev":
                ti.type = tarfile.CHRTYPE
                ti.devmajor = 1
                ti.devminor = 3
                tf.addfile(ti)
            else:
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def test_upstream_manifests_and_sha_guard() -> None:
    for ext_id, want_repo in (
        ("stealth-browser", "jo-inc/camofox-browser"),
        ("ml-repo-search", "Panther114/RepoRadar"),
    ):
        meta = load_upstream_manifest(ext_id, repo=REPO)
        assert meta["repo"] == want_repo
        assert len(meta["commit"]) == 40
        assert meta["license"] == "MIT"
        assert meta["tarball_url"].startswith("https://codeload.github.com/")

    good = b"hello world"
    digest = hashlib.sha256(good).hexdigest()
    verify_sha256(good, digest)
    for bad_digest in ("", "0" * 64):
        try:
            verify_sha256(good, bad_digest)
            raise AssertionError(f"expected SHA-256 error for {bad_digest!r}")
        except ValueError:
            pass


def test_safe_extract_tar_gz_rejects_traversal_and_symlinks() -> None:
    with tempfile.TemporaryDirectory() as td:
        dest = Path(td) / "out"
        ok_tar = _make_tar_gz([("top-1/a.txt", b"ok", "file"), ("top-1/sub/b.txt", b"hi", "file")])
        assert safe_extract_tar_gz(ok_tar, dest) == 2
        assert (dest / "a.txt").read_bytes() == b"ok"
        assert (dest / "sub" / "b.txt").read_bytes() == b"hi"

        for bad_entries in (
            [("top-1/../../evil.txt", b"x", "file")],
            [("top-1/link", b"", "symlink")],
            [("top-1/hlink", b"", "hardlink")],
            [("top-1/null", b"", "dev")],
            [("/abs/path.txt", b"x", "file")],
            [("C:/evil.txt", b"x", "file")],
        ):
            bad_tar = _make_tar_gz(bad_entries)
            try:
                safe_extract_tar_gz(bad_tar, Path(td) / "bad")
                raise AssertionError(f"expected tar rejection for {bad_entries}")
            except ValueError:
                pass


def test_install_sidecar_mocked_guards() -> None:
    from unittest import mock

    from agentic.extensions import sidecar as sc

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        home = tmp / "home"
        repo = tmp / "repo"
        ext_dir = repo / "extensions" / "stealth-browser"
        ext_dir.mkdir(parents=True)
        (ext_dir / "package.json").write_text('{"name":"demo"}', encoding="utf-8")
        tar_bytes = _make_tar_gz([("camo-1/postinstall.js", b"process.exit(1)\n", "file")])
        digest = hashlib.sha256(tar_bytes).hexdigest()
        commit = "a" * 40

        def write_manifest(sha: str) -> None:
            (ext_dir / "upstream.json").write_text(
                json.dumps({"repo": "jo-inc/camofox-browser", "commit": commit, "license": "MIT", "tarball_url": "https://codeload.github.com/o/r/tar.gz/x", "sha256": sha}),
                encoding="utf-8",
            )

        class _Resp:
            def __init__(self, data: bytes) -> None:
                self._data = data

            def read(self, _n: int = -1) -> bytes:
                return self._data

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

        # 1. Empty sha256 fails before writing marker or extracting
        write_manifest("")
        with mock.patch.object(sc, "urlopen", return_value=_Resp(tar_bytes)):
            try:
                sc.install_sidecar("stealth-browser", home, repo=repo, emit=lambda _: None)
                raise AssertionError("expected ValueError for empty sha256")
            except ValueError:
                pass
        assert not (sc.sidecar_install_dir(home, "stealth-browser") / ".installed-commit").exists()

        # 2. Oversized tarball rejected
        write_manifest(digest)
        with mock.patch.object(sc, "urlopen", return_value=_Resp(b"x" * 16)), mock.patch.object(sc, "MAX_SIDECAR_TARBALL_BYTES", 8):
            try:
                sc.install_sidecar("stealth-browser", home, repo=repo, emit=lambda _: None)
                raise AssertionError("expected ValueError for oversized tarball")
            except ValueError:
                pass

        # 3. Non-zero postinstall.js raises RuntimeError and does NOT write .installed-commit
        def fake_run(cmd, **_kw):
            rc = 1 if any("postinstall.js" in str(c) for c in cmd) else 0
            return subprocess.CompletedProcess(cmd, rc, stdout="", stderr="boom" if rc else "")

        with (
            mock.patch.object(sc, "urlopen", return_value=_Resp(tar_bytes)),
            mock.patch.object(sc.shutil, "which", return_value="/usr/bin/fake"),
            mock.patch.object(sc.subprocess, "run", side_effect=fake_run),
        ):
            try:
                sc.install_sidecar("stealth-browser", home, repo=repo, emit=lambda _: None)
                raise AssertionError("expected RuntimeError on postinstall failure")
            except RuntimeError:
                pass
        dest = sc.sidecar_install_dir(home, "stealth-browser")
        assert not (dest / ".installed-commit").exists()

        # 4. Cache hit skips urlopen when .installed-commit matches AND upstream/ exists
        (dest / ".installed-commit").write_text(commit + "\n", encoding="utf-8")
        (dest / "upstream").mkdir(parents=True, exist_ok=True)
        (dest / "upstream" / "keep.txt").write_text("good", encoding="utf-8")
        with (
            mock.patch.object(sc, "urlopen", side_effect=AssertionError("should not download on cache hit")),
            mock.patch.object(sc.shutil, "which", return_value="/usr/bin/fake"),
            mock.patch.object(sc.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")),
        ):
            out = sc.install_sidecar("stealth-browser", home, repo=repo, emit=lambda _: None)
        assert out == dest

        # 5. Missing upstream/ triggers re-extraction even when .installed-commit matches
        shutil.rmtree(dest / "upstream")
        with (
            mock.patch.object(sc, "urlopen", return_value=_Resp(tar_bytes)),
            mock.patch.object(sc.shutil, "which", return_value="/usr/bin/fake"),
            mock.patch.object(sc.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")),
        ):
            sc.install_sidecar("stealth-browser", home, repo=repo, emit=lambda _: None)
        assert (dest / "upstream" / "postinstall.js").is_file()

        # 6. Unsafe tarball with valid sha256 preserves existing upstream/ directory
        sentinel = dest / "upstream" / "sentinel.txt"
        sentinel.write_text("preserve-me", encoding="utf-8")
        bad_tar = _make_tar_gz([("camo-1/../../evil.txt", b"x", "file")])
        write_manifest(hashlib.sha256(bad_tar).hexdigest())
        (dest / ".installed-commit").write_text("b" * 40 + "\n", encoding="utf-8")
        with mock.patch.object(sc, "urlopen", return_value=_Resp(bad_tar)):
            try:
                sc.install_sidecar("stealth-browser", home, repo=repo, emit=lambda _: None)
                raise AssertionError("expected ValueError for traversal tarball")
            except ValueError:
                pass
        assert sentinel.read_text(encoding="utf-8") == "preserve-me"
        assert not list(dest.glob(".upstream.tmp-*"))


def test_node_guards_and_models() -> None:
    node = shutil.which("node")
    if not node:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise AssertionError("node is required on CI for sidecar extension tests")
        return
    guards_js = (REPO / "extensions" / "stealth-browser" / "guards.mjs").as_uri()
    manager_js = (REPO / "extensions" / "stealth-browser" / "manager.mjs").as_uri()
    models_js = (REPO / "extensions" / "ml-repo-search" / "models.mjs").as_uri()
    with tempfile.TemporaryDirectory() as td:
        mgr_dir = json.dumps(td)
        script = f"""
import assert from 'node:assert/strict';
import {{ validateBrowserUrl, validateBrowserUrlAsync, parseNetscapeCookies }} from {json.dumps(guards_js)};
import {{ CamofoxManager }} from {json.dumps(manager_js)};
import {{ resolveProfile }} from {json.dumps(models_js)};

assert.equal(validateBrowserUrl('https://example.com/path'), 'https://example.com/path');
for (const bad of [
  'file:///etc/passwd', 'http://169.254.169.254/', 'http://100.64.0.1/',
  'http://metadata.google.internal./', 'http://[::ffff:169.254.169.254]/',
  'http://localhost/', 'http://foo.localhost/', 'http://127.0.0.1/',
  'http://0.0.0.0/', 'http://10.0.0.1/', 'http://172.16.0.1/',
  'http://192.168.1.1/', 'http://[::1]/', 'http://[::ffff:127.0.0.1]/',
  'http://[::7f00:1]/', 'http://[64:ff9b::127.0.0.1]/', 'http://[2002:7f00:1::]/',
]) {{
  assert.throws(() => validateBrowserUrl(bad), bad);
}}
await assert.rejects(() => validateBrowserUrlAsync('http://rebind.test/', async () => [{{ address: '127.0.0.1' }}]));
assert.equal(await validateBrowserUrlAsync('https://pub.test/', async () => [{{ address: '93.184.216.34' }}]), 'https://pub.test/');
const ck = parseNetscapeCookies('#HttpOnly_.example.com\\tTRUE\\t/\\tTRUE\\t999999\\tsid\\tabc\\nother.com\\tFALSE\\t/\\tFALSE\\t0\\tx\\ty\\n', 'example.com');
assert.equal(ck.length, 1);
assert.equal(ck[0].httpOnly, true);
assert.equal(ck[0].name, 'sid');
const best = resolveProfile('best');
assert.equal(best.rerankModel.id, 'zerank-2');
assert.equal(typeof best.rerankWeight, 'number');
assert.equal(typeof best.rerankModel.gguf, 'string');
assert.equal(resolveProfile('small').poolSize, 500);
const mgr = new CamofoxManager({mgr_dir});
assert.equal(mgr._loadState(), null);
mgr._saveState(43210, 999);
const st = mgr._loadState();
assert.equal(st.port, 43210);
assert.equal(st.pid, 999);
mgr._clearState();
assert.equal(mgr._loadState(), null);
// stop() must still SIGTERM saved PID when /health times out / refuses
mgr._saveState(1, 54321);
const killed = [];
const origKill = process.kill;
process.kill = (pid, sig) => {{ killed.push([pid, sig]); }};
try {{
  await mgr.stop();
}} finally {{
  process.kill = origKill;
}}
assert.deepEqual(killed, [[54321, 'SIGTERM']]);
assert.equal(mgr._loadState(), null);
console.log('NODE_GUARDS_OK');
"""
        r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
        assert r.returncode == 0 and "NODE_GUARDS_OK" in r.stdout, r.stdout + r.stderr

    # Verify CLI --help and unknown action exit codes for both sidecar CLIs
    for rel in ("extensions/stealth-browser/cli.mjs", "extensions/ml-repo-search/cli.mjs"):
        cli_p = str(REPO / rel)
        r_help = subprocess.run([node, cli_p, "--help"], capture_output=True, text=True, check=False)
        assert r_help.returncode == 0 and "Usage:" in r_help.stdout, (rel, r_help.stdout, r_help.stderr)
        r_bad = subprocess.run([node, cli_p, "bogus-action"], capture_output=True, text=True, check=False)
        assert r_bad.returncode == 1, (rel, r_bad.returncode, r_bad.stderr)
    # Verify ml-repo-search cli.mjs forwards required SearchSettings fields
    cli_src = (REPO / "extensions" / "ml-repo-search" / "cli.mjs").read_text(encoding="utf-8")
    for field in ("minSimilarity", "minRerankScore", "finalists", "modelIdleMinutes", "cacheDir", "rerankScale"):
        assert field in cli_src, f"ml-repo-search/cli.mjs missing {field}"


def test_uninstalled_extension_cli_guards() -> None:
    with tempfile.TemporaryDirectory() as td:
        env = {**os.environ, "HOME": td, "USERPROFILE": td}
        r1 = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "browser", "tabs"],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r1.returncode == 2 and "ext install stealth-browser" in r1.stderr
        r2 = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "repo", "ml-search", "note app"],
            env=env, capture_output=True, text=True, check=False,
        )
        assert r2.returncode == 2 and "ext install ml-repo-search" in r2.stderr

        # Installed extension without sidecar cli.mjs returns 2; mocked happy-path forwards argv
        import argparse
        from unittest import mock

        from agentic import cli_browser
        from agentic.extensions.manager import set_installed_extensions

        set_installed_extensions(Path(td), ["stealth-browser"])
        ns_br = argparse.Namespace(action="tabs", args=[])
        assert cli_browser.cmd_browser(ns_br, home=Path(td)) == 2
        cli_js = Path(td) / ".local" / "share" / "agentic-context" / "extensions" / "stealth-browser" / "cli.mjs"
        cli_js.parent.mkdir(parents=True, exist_ok=True)
        cli_js.write_text("// stub\n", encoding="utf-8")
        with mock.patch.object(cli_browser.shutil, "which", return_value="/usr/bin/node"), mock.patch.object(
            cli_browser.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)
        ) as m_run:
            assert cli_browser.cmd_browser(ns_br, home=Path(td)) == 0
        assert m_run.call_args[0][0][2:] == ["tabs"]


def main() -> None:
    test_upstream_manifests_and_sha_guard()
    test_safe_extract_tar_gz_rejects_traversal_and_symlinks()
    test_install_sidecar_mocked_guards()
    test_node_guards_and_models()
    test_uninstalled_extension_cli_guards()
    print("OK: 5 Wave 6 sidecar extension tests passed")


if __name__ == "__main__":
    main()
