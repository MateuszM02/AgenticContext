"""Quota-free GitHub client with SQLite ETag cache, immutable-SHA raw cache, git ls-remote, and tarball fallback."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from agentic.common import is_sqlite_corruption_error, quarantine_sqlite_db, safe_home

UA = "AgenticContext (+https://github.com/MateuszM02/AgenticContext)"
_VALID_GH_SEGMENT = re.compile(r"^[A-Za-z0-9._-]+$")
_SHA40 = re.compile(r"^[0-9a-f]{40}$")
MAX_API_BYTES = 10 * 1024 * 1024
MAX_RAW_TEXT_BYTES = 10 * 1024 * 1024
MAX_RAW_BUF_BYTES = 25 * 1024 * 1024
MAX_TARBALL_GZ_BYTES = 50 * 1024 * 1024

_token_lock = threading.Lock()
_token_cache: str | None = None
_token_checked = False
_token_checked_at = 0.0
_db_lock = threading.Lock()
_db_conns: dict[str, sqlite3.Connection] = {}


class GitHubError(RuntimeError):
    """HTTP or API error raised by GitHub client calls."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


def default_cache_dir(home: Path | None = None) -> Path:
    base = (home or safe_home(fallback_cwd=True) or Path.cwd())
    return base / ".cache" / "agentic-context"


def assert_repo_part(value: str, label: str) -> str:
    if not value or value in (".", "..") or not _VALID_GH_SEGMENT.match(value):
        raise ValueError(f"Invalid GitHub {label}: {value!r}")
    return value


def assert_safe_ref(ref: str) -> str:
    if not ref or ref.startswith("-") or ".." in ref or re.search(r"[\s?#\\\0]", ref):
        raise ValueError(f"Invalid GitHub ref: {ref!r}")
    return ref


def validate_raw_path(file_path: str) -> list[str]:
    if not file_path or re.search(r"[?#\\\0]", file_path):
        raise ValueError(f"Invalid GitHub file path: {file_path!r}")
    segs = file_path.split("/")
    if any(not s or s in (".", "..") for s in segs):
        raise ValueError(f"Invalid GitHub file path: {file_path!r}")
    return segs


def parse_repo(raw: str) -> tuple[str, str]:
    """Parses `owner/name`, GitHub URL, or `owner/name/sub/path` into validated `(owner, repo)`."""
    cleaned = re.sub(r"^https?://github\.com/", "", (raw or "").strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\.git$", "", cleaned.rstrip("/"))
    parts = cleaned.split("/")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise ValueError(f'Expected "owner/name", got {raw!r}')
    return assert_repo_part(parts[0], "owner"), assert_repo_part(parts[1], "repo")


def reset_token_cache() -> None:
    """Clears cached GitHub token (intended for tests)."""
    global _token_cache, _token_checked, _token_checked_at
    with _token_lock:
        _token_cache = None
        _token_checked = False
        _token_checked_at = 0.0


def _gh_candidates() -> list[str]:
    cands: list[str] = []
    which_gh = shutil.which("gh")
    if which_gh:
        cands.append(which_gh)
    if os.name == "nt":
        for env_key in ("ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env_key)
            if base:
                p = Path(base) / "GitHub CLI" / "gh.exe"
                if p.is_file():
                    cands.append(str(p))
    else:
        for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh"):
            if Path(p).is_file() and p not in cands:
                cands.append(p)
    return cands


def github_token() -> str | None:
    """Resolves GITHUB_TOKEN/GH_TOKEN or `gh auth token` with a 60s cache when missing."""
    global _token_cache, _token_checked, _token_checked_at
    with _token_lock:
        if _token_checked and (_token_cache is not None or (time.monotonic() - _token_checked_at) < 60.0):
            return _token_cache
        _token_checked = True
        _token_checked_at = time.monotonic()
        env_tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if env_tok.strip():
            _token_cache = env_tok.strip()
            return _token_cache
        found: str | None = None
        for gh_bin in _gh_candidates():
            try:
                r = subprocess.run(
                    [gh_bin, "auth", "token"],
                    capture_output=True, text=True, timeout=5, check=False,
                )
                tok = r.stdout.strip() if r.returncode == 0 else ""
                if tok:
                    found = tok
                    break
            except (OSError, subprocess.SubprocessError):
                continue
        _token_cache = found
        return _token_cache


def _open_cache_db(db_path: Path) -> sqlite3.Connection:
    key = str(db_path.resolve())
    with _db_lock:
        existing = _db_conns.get(key)
        if existing is not None:
            return existing
        db_path.parent.mkdir(parents=True, exist_ok=True)

        def _init_once() -> sqlite3.Connection:
            conn = sqlite3.connect(str(db_path), timeout=5.0, check_same_thread=False)
            try:
                conn.execute("PRAGMA busy_timeout = 5000")
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS http "
                    "(url TEXT PRIMARY KEY, etag TEXT, body TEXT NOT NULL, fetched_at REAL NOT NULL)"
                )
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS raw "
                    "(key TEXT PRIMARY KEY, body TEXT NOT NULL, fetched_at REAL NOT NULL)"
                )
                conn.commit()
                return conn
            except Exception:
                conn.close()
                raise

        try:
            conn = _init_once()
        except sqlite3.DatabaseError as exc:
            if not is_sqlite_corruption_error(exc):
                raise
            quarantine_sqlite_db(db_path)
            conn = _init_once()
        _db_conns[key] = conn
        return conn


def _evict_and_quarantine(db_path: Path) -> sqlite3.Connection:
    key = str(db_path.resolve())
    with _db_lock:
        old = _db_conns.pop(key, None)
        if old is not None:
            try:
                old.close()
            except Exception:
                pass
        quarantine_sqlite_db(db_path)
    return _open_cache_db(db_path)


def close_github_cache() -> None:
    """Closes all open github.db SQLite handles."""
    with _db_lock:
        for conn in _db_conns.values():
            try:
                conn.close()
            except Exception:
                pass
        _db_conns.clear()


def _read_bounded(resp, max_bytes: int, label: str) -> bytes:
    cl = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
    if cl and str(cl).isdigit() and int(cl) > max_bytes:
        raise GitHubError(f"{label} exceeds {max_bytes} byte limit", 413)
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise GitHubError(f"{label} exceeds {max_bytes} byte limit", 413)
        chunks.append(chunk)
    return b"".join(chunks)


def _api_headers(etag: str | None = None) -> dict[str, str]:
    headers = {
        "User-Agent": UA,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    tok = github_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    if etag:
        headers["If-None-Match"] = etag
    return headers


def gh_api(path_or_url: str, *, max_age_sec: int = 3600, cache_db: Path | None = None, timeout: int = 30):
    """GETs a GitHub API path or URL with ETag caching (304 responses reuse cache for free)."""
    url = path_or_url if path_or_url.startswith("http") else f"https://api.github.com{path_or_url}"
    parsed = urlparse(url)
    if f"{parsed.scheme}://{parsed.netloc}" != "https://api.github.com":
        raise ValueError(f"Refusing GitHub API request to unexpected origin: {parsed.scheme}://{parsed.netloc}")

    db_file = cache_db or (default_cache_dir() / "github.db")
    conn = _open_cache_db(db_file)
    try:
        with _db_lock:
            row = conn.execute("SELECT etag, body, fetched_at FROM http WHERE url = ?", (url,)).fetchone()
    except sqlite3.DatabaseError as exc:
        if not is_sqlite_corruption_error(exc):
            raise
        conn = _evict_and_quarantine(db_file)
        row = None
    if row and max_age_sec > 0 and (time.time() - float(row[2])) < max_age_sec:
        return json.loads(row[1])

    req = Request(url, headers=_api_headers(etag=row[0] if row else None))
    try:
        with urlopen(req, timeout=timeout) as resp:
            body_bytes = _read_bounded(resp, MAX_API_BYTES, url)
            etag = resp.headers.get("ETag") if resp.headers else None
            text = body_bytes.decode("utf-8", errors="replace")
            data = json.loads(text)
            with _db_lock:
                conn.execute(
                    "INSERT OR REPLACE INTO http (url, etag, body, fetched_at) VALUES (?, ?, ?, ?)",
                    (url, etag, text, time.time()),
                )
                conn.commit()
            return data
    except HTTPError as exc:
        status = exc.code
        exc.close()
        if status == 304 and row:
            with _db_lock:
                conn.execute("UPDATE http SET fetched_at = ? WHERE url = ?", (time.time(), url))
                conn.commit()
            return json.loads(row[1])
        if status in (403, 429) and row:
            return json.loads(row[1])
        raise GitHubError(f"GitHub HTTP {status} for {url}", status) from exc
    except (URLError, OSError) as exc:
        if row:
            return json.loads(row[1])
        raise GitHubError(f"GitHub request failed for {url}: {exc}", 0) from exc


def _ls_remote(owner: str, repo: str, ref: str) -> str | None:
    if not shutil.which("git"):
        return None
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        r = subprocess.run(
            ["git", "ls-remote", "--", f"https://github.com/{owner}/{repo}.git", ref],
            capture_output=True, text=True, timeout=20, env=env, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    lines = [ln.split("\t", 1) for ln in r.stdout.splitlines() if "\t" in ln]
    wanted = ["HEAD"] if ref == "HEAD" else [f"refs/heads/{ref}", f"refs/tags/{ref}^{{}}", f"refs/tags/{ref}"]
    for w in wanted:
        for sha, rname in lines:
            if rname == w and _SHA40.match(sha):
                return sha
    return None


def gh_head_sha(owner: str, repo: str, ref: str = "HEAD", *, cache_db: Path | None = None) -> str:
    """Resolves a ref to a 40-hex commit SHA using zero-quota `git ls-remote` before API fallback."""
    safe_o = assert_repo_part(owner, "owner")
    safe_r = assert_repo_part(repo, "repo")
    safe_ref = assert_safe_ref(ref)
    if _SHA40.match(safe_ref):
        return safe_ref
    via_git = _ls_remote(safe_o, safe_r, safe_ref)
    if via_git:
        return via_git
    commit = gh_api(f"/repos/{safe_o}/{safe_r}/commits/{quote(safe_ref, safe='')}", cache_db=cache_db)
    return str(commit["sha"])


def _raw_request(owner: str, repo: str, ref: str, file_path: str, max_bytes: int, timeout: int = 30) -> bytes | None:
    safe_o = assert_repo_part(owner, "owner")
    safe_r = assert_repo_part(repo, "repo")
    safe_ref = assert_safe_ref(ref)
    segs = validate_raw_path(file_path)
    url = (
        f"https://raw.githubusercontent.com/{safe_o}/{safe_r}/"
        f"{'/'.join(quote(s, safe='') for s in safe_ref.split('/'))}/"
        f"{'/'.join(quote(s, safe='') for s in segs)}"
    )
    headers = {"User-Agent": UA}
    tok = github_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    req = Request(url, headers=headers)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return _read_bounded(resp, max_bytes, f"{safe_o}/{safe_r}/{file_path}")
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if code == 404:
            return None
        raise GitHubError(f"raw.githubusercontent.com {code} for {safe_o}/{safe_r}/{file_path}", code) from exc


def gh_raw(owner: str, repo: str, ref: str, file_path: str, *, cache_db: Path | None = None) -> str | None:
    """Fetches a file's text from raw.githubusercontent.com (cached forever for 40-hex commit SHAs)."""
    immutable = bool(_SHA40.match(ref))
    key = f"{owner}/{repo}@{ref}:{file_path}"
    db_file = cache_db or (default_cache_dir() / "github.db")
    conn = _open_cache_db(db_file)
    if immutable:
        try:
            with _db_lock:
                row = conn.execute("SELECT body FROM raw WHERE key = ?", (key,)).fetchone()
            if row:
                return str(row[0])
        except sqlite3.DatabaseError as exc:
            if not is_sqlite_corruption_error(exc):
                raise
            conn = _evict_and_quarantine(db_file)
    data = _raw_request(owner, repo, ref, file_path, MAX_RAW_TEXT_BYTES)
    if data is None:
        return None
    text = data.decode("utf-8", errors="replace")
    if immutable:
        with _db_lock:
            conn.execute("INSERT OR REPLACE INTO raw (key, body, fetched_at) VALUES (?, ?, ?)", (key, text, time.time()))
            conn.commit()
    return text


def gh_raw_bytes(owner: str, repo: str, ref: str, file_path: str) -> bytes | None:
    """Fetches raw file bytes from raw.githubusercontent.com (for binary skill assets)."""
    return _raw_request(owner, repo, ref, file_path, MAX_RAW_BUF_BYTES, timeout=60)


def _tarball_tree(owner: str, repo: str, ref: str) -> list[dict]:
    url = f"https://codeload.github.com/{owner}/{repo}/tar.gz/{quote(ref, safe='')}"
    req = Request(url, headers={"User-Agent": UA})
    try:
        with urlopen(req, timeout=120) as resp:
            gz = _read_bounded(resp, MAX_TARBALL_GZ_BYTES, f"tarball {owner}/{repo}")
    except HTTPError as exc:
        code = exc.code
        exc.close()
        raise GitHubError(f"codeload {code} for {owner}/{repo}@{ref}", code) from exc
    entries: list[dict] = []
    with tarfile.open(fileobj=io.BytesIO(gz), mode="r:gz") as tf:
        for member in tf.getmembers():
            raw_name = member.name.lstrip("./")
            if "/" not in raw_name:
                continue
            rel = raw_name.split("/", 1)[1].rstrip("/")
            if not rel or ".." in rel.split("/"):
                continue
            if member.isdir():
                entries.append({"path": rel, "type": "tree"})
            elif member.isfile():
                entries.append({"path": rel, "type": "blob", "size": member.size})
    return entries


def gh_tree(owner: str, repo: str, sha: str, *, cache_db: Path | None = None) -> list[dict]:
    """Lists all files in a GitHub repo at commit `sha`, falling back to codeload tarball on rate limit/truncation."""
    safe_o = assert_repo_part(owner, "owner")
    safe_r = assert_repo_part(repo, "repo")
    safe_sha = assert_safe_ref(sha)
    key = f"tarball-tree:{safe_o}/{safe_r}@{safe_sha}"
    db_file = cache_db or (default_cache_dir() / "github.db")
    conn = _open_cache_db(db_file)
    try:
        with _db_lock:
            row = conn.execute("SELECT body FROM raw WHERE key = ?", (key,)).fetchone()
        if row:
            return json.loads(row[0])
    except sqlite3.DatabaseError as exc:
        if not is_sqlite_corruption_error(exc):
            raise
        conn = _evict_and_quarantine(db_file)
    try:
        tree_resp = gh_api(
            f"/repos/{safe_o}/{safe_r}/git/trees/{quote(safe_sha, safe='')}?recursive=1",
            max_age_sec=365 * 24 * 3600,
            cache_db=db_file,
        )
        if not tree_resp.get("truncated"):
            return list(tree_resp.get("tree") or [])
    except GitHubError as exc:
        if exc.status not in (403, 429):
            raise
    entries = _tarball_tree(safe_o, safe_r, safe_sha)
    if _SHA40.match(safe_sha):
        with _db_lock:
            conn.execute(
                "INSERT OR REPLACE INTO raw (key, body, fetched_at) VALUES (?, ?, ?)",
                (key, json.dumps(entries), time.time()),
            )
            conn.commit()
    return entries
