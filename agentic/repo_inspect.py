"""Zero-clone GitHub repository tree and file inspection backed by agentic.github_client."""
from __future__ import annotations

from pathlib import Path

from agentic.github_client import gh_head_sha, gh_raw, gh_tree, parse_repo


def repo_tree(
    repo_ref: str,
    *,
    subpath: str = "",
    ref: str = "HEAD",
    recursive: bool = False,
    limit: int = 500,
    cache_db: Path | None = None,
) -> dict:
    """Returns files/directories of a GitHub repo at `ref` without cloning."""
    owner, repo = parse_repo(repo_ref)
    sha = gh_head_sha(owner, repo, ref, cache_db=cache_db)
    tree = gh_tree(owner, repo, sha, cache_db=cache_db)
    clean = (subpath or "").strip("/")
    prefix = f"{clean}/" if clean else ""
    inside = [t for t in tree if str(t.get("path", "")).startswith(prefix) and t.get("path") != clean]
    shown = inside if recursive else [t for t in inside if "/" not in str(t.get("path", ""))[len(prefix):]]
    entries = [
        {
            "type": "tree" if t.get("type") == "tree" else "blob",
            "path": str(t.get("path", ""))[len(prefix):],
            **({"size": t["size"]} if t.get("type") == "blob" and t.get("size") is not None else {}),
        }
        for t in shown[:limit]
    ]
    return {
        "repo": f"{owner}/{repo}",
        "sha": sha,
        "path": clean,
        "entries": entries,
        "total": len(shown),
        "truncated": len(shown) > limit,
    }


def repo_read_file(
    repo_ref: str,
    file_path: str,
    *,
    ref: str = "HEAD",
    offset: int = 0,
    max_chars: int = 40000,
    cache_db: Path | None = None,
) -> dict:
    """Reads a single file from a GitHub repo with character-offset pagination."""
    owner, repo = parse_repo(repo_ref)
    sha = gh_head_sha(owner, repo, ref, cache_db=cache_db)
    clean_path = (file_path or "").lstrip("/")
    body = gh_raw(owner, repo, sha, clean_path, cache_db=cache_db)
    if body is None:
        raise FileNotFoundError(f"{clean_path} not found in {owner}/{repo}@{sha}")
    start = max(0, int(offset))
    cap = max(1, int(max_chars))
    chunk = body[start : start + cap]
    remaining = max(0, len(body) - start - len(chunk))
    return {
        "repo": f"{owner}/{repo}",
        "sha": sha,
        "path": clean_path,
        "offset": start,
        "totalChars": len(body),
        "remaining": remaining,
        "content": chunk,
    }
