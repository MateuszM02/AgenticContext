"""Sync GitHub skill repos, Claude plugin marketplaces, and opt-in community catalog into SkillCatalog."""
from __future__ import annotations

import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

from agentic.common import read_json, safe_home, write_json
from agentic.github_client import UA, gh_head_sha, gh_raw, gh_tree, parse_repo
from agentic.skills_catalog.catalog import SkillCatalog
from agentic.yaml_frontmatter import split_frontmatter

COMMUNITY_CATALOG_URL = "https://raw.githubusercontent.com/gengirish/skills-mcp/3632d48a7b9f/data/catalog.json"
DEFAULT_SOURCES: tuple[dict, ...] = (
    {"key": "anthropic-skills", "owner": "anthropics", "repo": "skills", "kind": "skills", "enabled": True},
    {
        "key": "anthropic-plugins",
        "owner": "anthropics",
        "repo": "claude-plugins-official",
        "kind": "marketplace",
        "enabled": True,
    },
)


def sources_config_path(home: Path | None = None) -> Path:
    base = home or safe_home(fallback_cwd=True) or Path.cwd()
    return base / ".config" / "agentic-context" / "skills-sources.json"


def load_sources_config(home: Path | None = None) -> dict:
    path = sources_config_path(home)
    if not path.is_file():
        return {"sources": [dict(s) for s in DEFAULT_SOURCES], "community": False}
    try:
        data = read_json(path)
    except SystemExit:
        return {"sources": [dict(s) for s in DEFAULT_SOURCES], "community": False}
    sources = data.get("sources")
    if not isinstance(sources, list):
        sources = [dict(s) for s in DEFAULT_SOURCES]
    return {"sources": sources, "community": bool(data.get("community", False))}


def save_sources_config(cfg: dict, home: Path | None = None) -> Path:
    path = sources_config_path(home)
    write_json(path, cfg)
    return path


def index_tree_by_dir(tree: list[dict]) -> tuple[dict[str, int], dict[str, str]]:
    """Indexes blob counts and LICENSE files per directory in O(|tree|)."""
    counts: dict[str, int] = {}
    licenses: dict[str, str] = {}
    for entry in tree:
        if entry.get("type") != "blob":
            continue
        raw_path = str(entry.get("path") or "")
        parts = raw_path.split("/")
        base = parts[-1]
        if base in ("LICENSE.txt", "LICENSE"):
            dir_key = "/".join(parts[:-1])
            if base == "LICENSE.txt" or dir_key not in licenses:
                licenses[dir_key] = raw_path
        prefix = ""
        for seg in parts[:-1]:
            prefix = f"{prefix}/{seg}" if prefix else seg
            counts[prefix] = counts.get(prefix, 0) + 1
        counts[""] = counts.get("", 0) + 1
    return counts, licenses


def _first_paragraph(md: str) -> str:
    _, body = split_frontmatter(md)
    for para in re.split(r"\r?\n\r?\n", body):
        clean = para.strip()
        if clean and not clean.startswith("#"):
            return " ".join(clean.split())[:300]
    return ""


def _skills_under(
    src: dict,
    owner: str,
    repo: str,
    sha: str,
    tree: list[dict],
    prefix: str,
    plugin: str | None,
    id_prefix: str,
    license_map: dict[str, str],
    cache_db: Path | None,
) -> list[dict]:
    files = [
        t for t in tree
        if t.get("type") == "blob"
        and re.search(r"(^|/)SKILL\.md$", str(t.get("path") or ""))
        and (not prefix or str(t.get("path") or "").startswith(prefix))
    ]
    if not files:
        return []

    def _fetch(entry: dict) -> dict | None:
        fpath = str(entry["path"])
        md = gh_raw(owner, repo, sha, fpath, cache_db=cache_db)
        if not md:
            return None
        fm, _ = split_frontmatter(md)
        sdir = "/".join(fpath.split("/")[:-1])
        name = str(fm.get("name") or sdir.split("/")[-1] or "skill").strip()
        desc = str(fm.get("description") or _first_paragraph(md)).strip()[:400]
        return {
            "id": f"{id_prefix}skill/{plugin + '/' if plugin else ''}{name}",
            "source": src["key"],
            "kind": "skill",
            "name": name,
            "description": desc,
            "plugin": plugin,
            "license": str(fm.get("license") or "") or license_map.get(sdir),
            "homepage": f"https://github.com/{owner}/{repo}/tree/{sha}/{sdir}",
            "location": {"owner": owner, "repo": repo, "ref": sha, "path": sdir},
            "extra": {},
        }

    with ThreadPoolExecutor(max_workers=min(8, len(files))) as pool:
        raw_items = [it for it in pool.map(_fetch, files) if it is not None]
    seen_ids: set[str] = set()
    for it in raw_items:
        if it["id"] in seen_ids:
            digest = hashlib.sha256(str(it["location"].get("path") or it["homepage"] or "").encode("utf-8")).hexdigest()[:8]
            it["id"] = f"{it['id']}-{digest}"
        seen_ids.add(it["id"])
    return raw_items


def _resolve_plugin_entry(entry: dict, default_owner: str, default_repo: str, default_sha: str) -> tuple[dict | None, str | None]:
    source = entry.get("source")
    if isinstance(source, str):
        rel = re.sub(r"^(?:\./)+", "", source).rstrip("/")
        return {"owner": default_owner, "repo": default_repo, "ref": default_sha, "path": rel}, None
    if isinstance(source, dict):
        stype = source.get("source")
        url = str(source.get("url") or "")
        sha = str(source.get("sha") or "HEAD")
        if stype in ("url", "git-subdir") and "github.com" in url:
            try:
                ow, rp = parse_repo(url)
            except ValueError:
                return None, url
            sub = str(source.get("path") or "").strip("/") if stype == "git-subdir" else ""
            return {"owner": ow, "repo": rp, "ref": sha, "path": sub}, url
        return None, url or None
    return None, str(entry.get("homepage") or "") or None


def sync_source(
    catalog: SkillCatalog,
    src: dict,
    *,
    force: bool = False,
    max_age_hours: int = 24,
    cache_db: Path | None = None,
) -> dict:
    """Syncs one GitHub skills or marketplace source into `catalog`."""
    key = src["key"]
    if not src.get("enabled", True):
        return {"source": key, "status": "skipped", "error": "disabled"}
    state = catalog.source_state(key)
    if not force and state["syncedAt"] and (time.time() - float(state["syncedAt"])) < max_age_hours * 3600:
        return {"source": key, "status": "unchanged", "sha": state["sha"]}
    owner, repo = src["owner"], src["repo"]
    try:
        sha = gh_head_sha(owner, repo, "HEAD", cache_db=cache_db)
        if not force and state["sha"] == sha:
            catalog.conn.execute(
                "INSERT OR REPLACE INTO sources (key, sha, synced_at, error) VALUES (?, ?, ?, NULL)",
                (key, sha, time.time()),
            )
            catalog.conn.commit()
            return {"source": key, "status": "unchanged", "sha": sha}
        tree = gh_tree(owner, repo, sha, cache_db=cache_db)
        _, licenses = index_tree_by_dir(tree)
        items: list[dict] = []
        if src.get("kind") == "marketplace":
            raw_mp = gh_raw(owner, repo, sha, ".claude-plugin/marketplace.json", cache_db=cache_db)
            mp = json.loads(raw_mp) if raw_mp else {}
            for plug in mp.get("plugins") or []:
                if not isinstance(plug, dict) or not plug.get("name"):
                    continue
                pname = str(plug["name"])
                loc, hp = _resolve_plugin_entry(plug, owner, repo, sha)
                items.append({
                    "id": f"{key}:plugin/{pname}",
                    "source": key,
                    "kind": "plugin",
                    "name": pname,
                    "description": str(plug.get("description") or "")[:400],
                    "plugin": pname,
                    "license": plug.get("license"),
                    "homepage": hp or (f"https://github.com/{loc['owner']}/{loc['repo']}" if loc else None),
                    "location": loc,
                    "extra": {"skills": plug.get("skills") or []},
                })
                if loc and loc["owner"] == owner and loc["repo"] == repo:
                    prefix = f"{loc['path']}/" if loc["path"] else ""
                    items.extend(
                        _skills_under(src, owner, repo, sha, tree, prefix, pname, f"{key}:", licenses, cache_db)
                    )
        else:
            items = _skills_under(src, owner, repo, sha, tree, "", None, f"{key}:", licenses, cache_db)
        catalog.replace_source_items(key, sha, items)
        return {"source": key, "status": "updated", "sha": sha, "items": len(items)}
    except Exception as exc:
        catalog.set_source_error(key, str(exc))
        return {"source": key, "status": "failed", "error": str(exc)}


def sync_community_catalog(catalog: SkillCatalog, *, url: str = COMMUNITY_CATALOG_URL) -> dict:
    """Fetches the opt-in community catalog JSON on demand (never vendored in git)."""
    try:
        req = Request(url, headers={"User-Agent": UA})
        with urlopen(req, timeout=30) as resp:
            raw = resp.read(20 * 1024 * 1024)
        rows = json.loads(raw.decode("utf-8", errors="replace"))
        if isinstance(rows, dict):
            rows = rows.get("skills") or rows.get("items") or []
        items: list[dict] = []
        seen_ids: set[str] = set()
        for row in rows:
            if not isinstance(row, dict) or not row.get("name"):
                continue
            repo_url = str(row.get("repo") or row.get("repository") or "")
            loc = None
            if "github.com" in repo_url:
                try:
                    ow, rp = parse_repo(repo_url)
                    loc = {"owner": ow, "repo": rp, "ref": str(row.get("ref") or "HEAD"), "path": str(row.get("path") or "").strip("/")}
                except ValueError:
                    loc = None
            name = str(row["name"])
            homepage = row.get("url") or repo_url or None
            item_id = f"community:skill/{name}"
            if item_id in seen_ids:
                digest = hashlib.sha256(f"{homepage or ''}|{json.dumps(loc, sort_keys=True)}".encode("utf-8")).hexdigest()[:8]
                item_id = f"{item_id}-{digest}"
            seen_ids.add(item_id)
            items.append({
                "id": item_id,
                "source": "community",
                "kind": "skill",
                "name": name,
                "description": str(row.get("description") or "")[:400],
                "plugin": None,
                "license": row.get("license"),
                "homepage": homepage,
                "location": loc,
                "extra": {},
            })
        catalog.replace_source_items("community", "remote-json", items)
        return {"source": "community", "status": "updated", "items": len(items)}
    except Exception as exc:
        catalog.set_source_error("community", str(exc))
        return {"source": "community", "status": "failed", "error": str(exc)}
