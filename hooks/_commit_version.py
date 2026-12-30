"""Version-bump and manifest-parity helpers backing hooks/commit_guard.py."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from _hook_io import git_run as _git_run_io

_RULE_RE = re.compile(
    r"(?i)every\s+commit.*bumps?\s+(?:its\s+)?(?:__)?version|bump\s+(?:its\s+|the\s+)?(?:__)?version.*every\s+commit"
)
_PYPROJECT_VER_RE = re.compile(r'(?ms)^\[project\]\s.*?\nversion\s*=\s*["\']([^"\']+)["\']')
_CARGO_VER_RE = re.compile(r'(?ms)^\[package\]\s.*?\nversion\s*=\s*["\']([^"\']+)["\']')
_INIT_VER_RE = re.compile(r'(?m)^__version__\s*=\s*["\']([^"\']+)["\']')
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")

_PLUGIN_MANIFESTS = (
    "plugin.json",
    ".antigravity-plugin/plugin.json",
    ".claude-plugin/plugin.json",
    ".gemini-plugin/plugin.json",
)
_NON_APP_PREFIXES = (".github/", "docs/", "tests/", "evals/", "reports/", "research_notes/")
_NON_APP_NAMES = {".gitignore", ".gitattributes", ".aiignore", "license", "changelog", "changelog.md"}
_NON_APP_EXTS = {".md", ".txt", ".rst"}


def _git(repo: Path, *args: str, text: bool = True) -> subprocess.CompletedProcess:
    return _git_run_io(repo, *args, timeout=8, text=text)


def _read_staged_or_wt(repo: Path, rel: str, staged: set[str], prefer_wt: set[str] = frozenset()) -> bytes | None:
    if rel in staged and rel not in prefer_wt:
        r = _git(repo, "show", f":{rel}", text=False)
        if r.returncode == 0:
            return r.stdout
    fp = repo / rel
    if fp.is_file():
        try:
            return fp.read_bytes()
        except OSError:
            return None
    return None


def _parse_version(rel: str, raw: bytes) -> str | None:
    txt = raw.decode("utf-8", errors="replace").strip()
    name = Path(rel).name
    if rel == "VERSION":
        line = txt.splitlines()[0].strip() if txt else ""
        return line if _SEMVER_RE.match(line) else None
    if name in ("package.json", "plugin.json"):
        try:
            val = json.loads(txt).get("version")
            return str(val).strip() if isinstance(val, str) and val.strip() else None
        except ValueError:
            return None
    if rel == "pyproject.toml":
        m = _PYPROJECT_VER_RE.search(txt)
        return m.group(1).strip() if m else None
    if rel == "Cargo.toml":
        m = _CARGO_VER_RE.search(txt)
        return m.group(1).strip() if m else None
    if name == "__init__.py":
        m = _INIT_VER_RE.search(txt)
        return m.group(1).strip() if m else None
    return None


def _discover_manifests(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> dict[str, str]:
    candidates = ["VERSION", "package.json", *_PLUGIN_MANIFESTS, "pyproject.toml", "Cargo.toml"]
    src_dir = repo / "src"
    if src_dir.is_dir():
        for init_py in sorted(src_dir.glob("*/__init__.py")):
            candidates.append(init_py.relative_to(repo).as_posix())
    versions: dict[str, str] = {}
    for rel in candidates:
        if rel not in staged and not (repo / rel).is_file():
            continue
        raw = _read_staged_or_wt(repo, rel, staged, prefer_wt)
        if raw is not None:
            ver = _parse_version(rel, raw)
            if ver:
                versions[rel] = ver
    return versions


def _is_app_file(rel: str, version_files: set[str]) -> bool:
    if rel in version_files:
        return False
    low = rel.lower()
    if any(low.startswith(p) for p in _NON_APP_PREFIXES):
        return False
    name = Path(low).name
    if name in _NON_APP_NAMES or name.startswith("changelog"):
        return False
    return Path(low).suffix not in _NON_APP_EXTS


def _version_rule_active(repo: Path) -> bool:
    if os.environ.get("AGENTIC_REQUIRE_VERSION_BUMP") == "1":
        return True
    if (repo / ".agentic-version-gate").is_file():
        return True
    for doc in ("CLAUDE.md", "AGENTS.md", "GEMINI.md"):
        p = repo / doc
        if p.is_file():
            try:
                if _RULE_RE.search(p.read_text(encoding="utf-8", errors="replace")):
                    return True
            except OSError:
                pass
    return False


def _check_versions(repo: Path, staged: set[str], prefer_wt: set[str] = frozenset()) -> str | None:
    if os.environ.get("AGENTIC_SKIP_VERSION_GATE") == "1":
        return None
    versions = _discover_manifests(repo, staged, prefer_wt)
    if not versions:
        return None

    groups: list[list[str]] = []
    pkg_plug = [k for k in ("package.json", *_PLUGIN_MANIFESTS) if k in versions]
    if len(pkg_plug) >= 2:
        groups.append(pkg_plug)
    init_pys = sorted(k for k in versions if k.endswith("/__init__.py"))
    ver_py = [k for k in ("VERSION", "pyproject.toml", *init_pys) if k in versions]
    if len(ver_py) >= 2:
        groups.append(ver_py)
    for grp in groups:
        if any(k in staged for k in grp):
            distinct = {versions[k] for k in grp}
            if len(distinct) > 1:
                summary = ", ".join(f"{k}={versions[k]}" for k in grp)
                return f"manifest versions out of sync ({summary}). Align them before committing."

    if "VERSION" in staged and "VERSION" in versions:
        cl_raw = _read_staged_or_wt(repo, "CHANGELOG.md", staged, prefer_wt)
        if cl_raw is not None:
            cl_txt = cl_raw.decode("utf-8", errors="replace")
            ver = versions["VERSION"]
            if not re.search(rf"(?m)^##\s+v?{re.escape(ver)}\b", cl_txt):
                return f"VERSION bumped to {ver} without a matching '## {ver}' heading in CHANGELOG.md."

    if _version_rule_active(repo):
        ver_set = set(versions.keys())
        app_staged = sorted(f for f in staged if _is_app_file(f, ver_set))
        if app_staged and not (staged & ver_set):
            targets = ", ".join(sorted(ver_set))
            sample = ", ".join(app_staged[:3])
            return (
                f"app code changed ({sample}) without bumping version ({targets}). "
                "Bump the version or set AGENTIC_SKIP_VERSION_GATE=1."
            )
    return None
