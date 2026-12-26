#!/usr/bin/env python3
"""Zero-LLM parity checker for desktop CLI repos: versions, CHANGELOG, line endings, and completions."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_PYPROJECT_VER_RE = re.compile(r'(?ms)^\[project\]\s.*?\nversion\s*=\s*["\']([^"\']+)["\']')
_INIT_VER_RE = re.compile(r'(?m)^__version__\s*=\s*["\']([^"\']+)["\']')
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")


def check_versions(root: Path) -> list[str]:
    issues: list[str] = []
    versions: dict[str, str] = {}
    ver_file = root / "VERSION"
    if ver_file.is_file():
        line = ver_file.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
        if _SEMVER_RE.match(line):
            versions["VERSION"] = line
        else:
            issues.append(f"VERSION: invalid semver {line!r}")

    pyproj = root / "pyproject.toml"
    if pyproj.is_file():
        m = _PYPROJECT_VER_RE.search(pyproj.read_text(encoding="utf-8", errors="replace"))
        if m:
            versions["pyproject.toml"] = m.group(1).strip()

    pkg_json = root / "package.json"
    if pkg_json.is_file():
        try:
            v = json.loads(pkg_json.read_text(encoding="utf-8")).get("version")
            if isinstance(v, str) and v.strip():
                versions["package.json"] = v.strip()
        except ValueError as e:
            issues.append(f"package.json: invalid JSON ({e})")

    src_dir = root / "src"
    if src_dir.is_dir():
        for init_py in sorted(src_dir.glob("*/__init__.py")):
            m = _INIT_VER_RE.search(init_py.read_text(encoding="utf-8", errors="replace"))
            if m:
                versions[init_py.relative_to(root).as_posix()] = m.group(1).strip()

    if len(set(versions.values())) > 1:
        summary = ", ".join(f"{k}={v}" for k, v in versions.items())
        issues.append(f"version mismatch: {summary}")

    cl = root / "CHANGELOG.md"
    if "VERSION" in versions and cl.is_file():
        ver = versions["VERSION"]
        cl_txt = cl.read_text(encoding="utf-8", errors="replace")
        if not re.search(rf"(?m)^##\s+v?{re.escape(ver)}\b", cl_txt):
            issues.append(f"CHANGELOG.md: missing '## {ver}' heading")
    return issues


def check_shell_and_completions(root: Path) -> list[str]:
    issues: list[str] = []
    targets: list[Path] = []
    for ext in ("*.sh", "*.bash", "*.zsh"):
        targets.extend(sorted(root.glob(ext)))
    comp_dir = root / "completions"
    if comp_dir.is_dir():
        targets.extend(sorted(p for p in comp_dir.rglob("*") if p.is_file()))

    seen: set[Path] = set()
    for p in targets:
        if p in seen:
            continue
        seen.add(p)
        raw = p.read_bytes()
        rel = p.relative_to(root).as_posix()
        is_unix = p.suffix.lower() in (".sh", ".bash", ".zsh") or raw.startswith(b"#compdef") or (
            raw.startswith(b"#!") and b"sh" in raw.splitlines()[0]
        )
        if is_unix:
            if raw.startswith(b"\xef\xbb\xbf"):
                issues.append(f"{rel}: UTF-8 BOM in Unix shell/completion file")
            if b"\r\n" in raw:
                issues.append(f"{rel}: CRLF line endings in Unix shell/completion file")
        if raw.startswith(b"#compdef") or p.suffix.lower() == ".zsh":
            txt = raw.decode("utf-8", errors="replace")
            if "words[CURRENT]" in txt and ":-" not in txt and '""' not in txt:
                issues.append(f"{rel}: zsh completion uses words[CURRENT] without empty-word fallback")
    return issues


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    root = Path(args[0] if args else ".").resolve()
    if not root.is_dir():
        print(f"error: not a directory: {root}", file=sys.stderr)
        return 2
    issues = [*check_versions(root), *check_shell_and_completions(root)]
    if issues:
        for item in issues:
            print(f"[FAIL] {item}")
        return 1
    print(f"[OK] CLI parity clean: {root}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
