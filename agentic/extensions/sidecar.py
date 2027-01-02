"""On-demand sidecar installer with SHA-256 verification and strict tar traversal/symlink rejection."""
from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import tarfile
from pathlib import Path
from urllib.request import Request, urlopen

from agentic import REPO
from agentic.common import is_safe_path_inside
from agentic.github_client import UA

MAX_SIDECAR_TARBALL_BYTES = 100 * 1024 * 1024


def sidecar_install_dir(home: Path, ext_id: str) -> Path:
    return home.resolve() / ".local" / "share" / "agentic-context" / "extensions" / ext_id


def load_upstream_manifest(ext_id: str, repo: Path = REPO) -> dict:
    path = repo / "extensions" / ext_id / "upstream.json"
    return json.loads(path.read_text(encoding="utf-8"))


def safe_extract_tar_gz(archive_bytes: bytes, dest: Path, *, strip_top: bool = True) -> int:
    """Safely extracts a .tar.gz strictly inside `dest`, rejecting `..`, absolute paths, and links."""
    root = dest.resolve()
    root.mkdir(parents=True, exist_ok=True)
    count = 0
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
        for member in tf.getmembers():
            if member.issym() or member.islnk() or member.isdev():
                raise ValueError(f"refusing unsafe tar link/device entry: {member.name!r}")
            raw = member.name.replace("\\", "/")
            if raw.startswith("/") or re_has_drive(raw):
                raise ValueError(f"refusing absolute tar entry: {member.name!r}")
            parts = [p for p in raw.split("/") if p and p != "."]
            if ".." in parts:
                raise ValueError(f"refusing path traversal tar entry: {member.name!r}")
            if strip_top:
                parts = parts[1:]
            if not parts:
                continue
            target = root.joinpath(*parts)
            if not is_safe_path_inside(root, target):
                raise ValueError(f"refusing escaping tar entry: {member.name!r}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                src = tf.extractfile(member)
                if src is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(src.read())
                if member.mode & 0o111 and os.name == "posix":
                    target.chmod(0o755)
                count += 1
    return count


def re_has_drive(name: str) -> bool:
    return len(name) >= 2 and name[1] == ":" and name[0].isalpha()


def verify_sha256(data: bytes, expected_hex: str) -> None:
    """Verifies SHA-256 digest (fail-closed when missing or mismatched)."""
    want = (expected_hex or "").strip().lower()
    if not want:
        raise ValueError("sidecar manifest missing sha256 digest")
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise ValueError(f"sidecar SHA-256 mismatch: expected {want}, got {got}")


def _extract_upstream_atomic(ext_id: str, meta: dict, upstream_dir: Path, commit: str, emit) -> None:
    url = str(meta["tarball_url"])
    emit(f"downloading {ext_id} upstream ({meta['repo']}@{commit[:7]})...")
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=120) as resp:
        raw = resp.read(MAX_SIDECAR_TARBALL_BYTES + 1)
    if len(raw) > MAX_SIDECAR_TARBALL_BYTES:
        raise ValueError(f"{ext_id} tarball exceeds {MAX_SIDECAR_TARBALL_BYTES} bytes")
    verify_sha256(raw, str(meta.get("sha256") or ""))

    dest = upstream_dir.parent
    dest.mkdir(parents=True, exist_ok=True)
    suffix = f"{os.getpid()}-{secrets.token_hex(4)}"
    tmp_dir = dest / f".upstream.tmp-{suffix}"
    bak_dir = dest / f".upstream.bak-{suffix}"
    moved_old = False
    try:
        safe_extract_tar_gz(raw, tmp_dir, strip_top=True)
        if upstream_dir.exists():
            upstream_dir.rename(bak_dir)
            moved_old = True
        tmp_dir.rename(upstream_dir)
        if moved_old:
            shutil.rmtree(bak_dir, ignore_errors=True)
    except Exception:
        if moved_old and not upstream_dir.exists() and bak_dir.exists():
            try:
                bak_dir.rename(upstream_dir)
            except OSError:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def _sync_sidecar_overlay(ext_src: Path, dest: Path) -> None:
    pkg_src = ext_src / "package.json"
    if pkg_src.is_file():
        shutil.copy2(pkg_src, dest / "package.json")
    for item in ext_src.iterdir():
        if item.name in ("upstream.json", "package.json"):
            continue
        dst_item = dest / item.name
        if item.is_dir():
            shutil.copytree(item, dst_item, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dst_item)


def _run_sidecar_build_steps(ext_id: str, dest: Path, upstream_dir: Path, profile: str | None) -> None:
    npm = shutil.which("npm")
    node = shutil.which("node")
    need_models = ext_id == "ml-repo-search" and bool(profile) and (dest / "cli.mjs").is_file()
    need_postinstall = ext_id == "stealth-browser" and (upstream_dir / "postinstall.js").is_file()
    if (dest / "package.json").is_file() and not npm:
        raise RuntimeError(f"npm is required to install sidecar extension '{ext_id}'")
    if ((dest / "build.mjs").is_file() or need_postinstall or need_models) and not node:
        raise RuntimeError(f"node is required to build sidecar extension '{ext_id}'")
    if npm and (dest / "package.json").is_file():
        env = {**os.environ, "CAMOFOX_SKIP_DOWNLOAD": "1"}
        subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=str(dest), env=env, check=True)
    if node and (dest / "build.mjs").is_file():
        subprocess.run([node, str(dest / "build.mjs")], cwd=str(dest), check=True)
    if node and need_postinstall:
        env = {**os.environ, "CAMOFOX_SKIP_DOWNLOAD": ""}
        r_pi = subprocess.run([node, str(upstream_dir / "postinstall.js")], cwd=str(upstream_dir), env=env, capture_output=True, text=True, check=False)
        if r_pi.returncode != 0:
            raise RuntimeError(f"stealth-browser postinstall.js failed ({r_pi.returncode}): {(r_pi.stderr or r_pi.stdout).strip()[:400]}")
    if node and need_models and profile:
        r_sm = subprocess.run([node, str(dest / "cli.mjs"), "setup-models", profile], cwd=str(dest), capture_output=True, text=True, check=False)
        if r_sm.returncode != 0:
            raise RuntimeError(f"ml-repo-search setup-models failed ({r_sm.returncode}): {(r_sm.stderr or r_sm.stdout).strip()[:400]}")


def install_sidecar(
    ext_id: str,
    home: Path,
    *,
    repo: Path = REPO,
    profile: str | None = None,
    emit=print,
) -> Path:
    """Downloads pinned upstream tarball and sets up node_modules/bundle inside ~/.local/share/agentic-context/extensions/<id>."""
    meta = load_upstream_manifest(ext_id, repo=repo)
    dest = sidecar_install_dir(home, ext_id)
    upstream_dir = dest / "upstream"
    marker = dest / ".installed-commit"
    commit = str(meta["commit"])

    need_extract = (
        not marker.is_file()
        or marker.read_text(encoding="utf-8").strip() != commit
        or not upstream_dir.is_dir()
    )
    if need_extract:
        _extract_upstream_atomic(ext_id, meta, upstream_dir, commit, emit)

    _sync_sidecar_overlay(repo / "extensions" / ext_id, dest)
    _run_sidecar_build_steps(ext_id, dest, upstream_dir, profile)
    marker.write_text(commit + "\n", encoding="utf-8")
    return dest
