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
            [("/abs/path.txt", b"x", "file")],
        ):
            bad_tar = _make_tar_gz(bad_entries)
            try:
                safe_extract_tar_gz(bad_tar, Path(td) / "bad")
                raise AssertionError(f"expected tar rejection for {bad_entries}")
            except ValueError:
                pass


def test_node_guards_and_models() -> None:
    node = shutil.which("node")
    if not node:
        return
    guards_js = (REPO / "extensions" / "stealth-browser" / "guards.mjs").as_uri()
    models_js = (REPO / "extensions" / "ml-repo-search" / "models.mjs").as_uri()
    script = f"""
import assert from 'node:assert/strict';
import {{ validateBrowserUrl, parseNetscapeCookies }} from {json.dumps(guards_js)};
import {{ resolveProfile }} from {json.dumps(models_js)};

assert.equal(validateBrowserUrl('https://example.com/path'), 'https://example.com/path');
for (const bad of ['file:///etc/passwd', 'http://169.254.169.254/', 'http://100.64.0.1/', 'http://metadata.google.internal./', 'http://[::ffff:169.254.169.254]/']) {{
  assert.throws(() => validateBrowserUrl(bad), bad);
}}
const ck = parseNetscapeCookies('#HttpOnly_.example.com\\tTRUE\\t/\\tTRUE\\t999999\\tsid\\tabc\\nother.com\\tFALSE\\t/\\tFALSE\\t0\\tx\\ty\\n', 'example.com');
assert.equal(ck.length, 1);
assert.equal(ck[0].httpOnly, true);
assert.equal(ck[0].name, 'sid');
assert.equal(resolveProfile('best').rerankModel.id, 'zerank-2');
assert.equal(resolveProfile('small').poolSize, 500);
console.log('NODE_GUARDS_OK');
"""
    r = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, check=False)
    assert r.returncode == 0 and "NODE_GUARDS_OK" in r.stdout, r.stdout + r.stderr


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


def main() -> None:
    test_upstream_manifests_and_sha_guard()
    test_safe_extract_tar_gz_rejects_traversal_and_symlinks()
    test_node_guards_and_models()
    test_uninstalled_extension_cli_guards()
    print("OK: 4 Wave 6 sidecar extension tests passed")


if __name__ == "__main__":
    main()
