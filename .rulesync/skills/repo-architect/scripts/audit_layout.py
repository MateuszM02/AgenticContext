#!/usr/bin/env python3
"""Deterministic repository layout and hygiene auditor (stdlib Python, zero LLM)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__", "dist", "build", ".pytest_cache", "target"}
_CODE_EXTS = {".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go", ".sh", ".ps1"}
_ONE_CMD_RE = re.compile(r"(?:git clone|gh repo clone|pip install|uv tool install|npm install|brew install|cargo install|curl -fsSL)")
_VERIFY_RE = re.compile(r"(?i)(?:verify|test|pytest|npm test|cargo test|go test)")
_PYPROJECT_VER_RE = re.compile(r'(?ms)^\[project\]\s.*?\nversion\s*=\s*["\']([^"\']+)["\']')


def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _version_checks(root: Path) -> list[dict]:
    found: dict[str, str] = {}
    ver_f = root / "VERSION"
    if ver_f.is_file():
        line = _read_text(ver_f).strip().splitlines()[0] if _read_text(ver_f).strip() else ""
        if line:
            found["VERSION"] = line
    pkg_f = root / "package.json"
    if pkg_f.is_file():
        try:
            v = json.loads(_read_text(pkg_f)).get("version")
            if isinstance(v, str) and v.strip():
                found["package.json"] = v.strip()
        except ValueError:
            pass
    for rel in ("plugin.json", ".antigravity-plugin/plugin.json", ".claude-plugin/plugin.json"):
        pf = root / rel
        if pf.is_file():
            try:
                v = json.loads(_read_text(pf)).get("version")
                if isinstance(v, str) and v.strip():
                    found[rel] = v.strip()
            except ValueError:
                pass
    pyp = root / "pyproject.toml"
    if pyp.is_file():
        m = _PYPROJECT_VER_RE.search(_read_text(pyp))
        if m:
            found["pyproject.toml"] = m.group(1).strip()

    issues: list[dict] = []
    pairs = [
        [k for k in ("package.json", "plugin.json", ".antigravity-plugin/plugin.json", ".claude-plugin/plugin.json") if k in found],
        [k for k in ("VERSION", "pyproject.toml") if k in found],
    ]
    for grp in pairs:
        if len(grp) >= 2 and len({found[k] for k in grp}) > 1:
            detail = ", ".join(f"{k}={found[k]}" for k in grp)
            issues.append({"id": "version_sync", "status": "warn", "detail": f"Manifest version mismatch: {detail}"})
    if not issues:
        issues.append({"id": "version_sync", "status": "ok", "detail": f"Manifests checked: {len(found)}"})
    return issues


def audit_repo(root: Path, max_loc: int = 500) -> list[dict]:
    checks: list[dict] = []

    # 1. README with one-command install near top
    readme = next((root / n for n in ("README.md", "readme.md") if (root / n).is_file()), None)
    if not readme:
        checks.append({"id": "readme", "status": "fail", "detail": "Missing README.md"})
    else:
        head = "\n".join(_read_text(readme).splitlines()[:35])
        has_cmd = bool(_ONE_CMD_RE.search(head))
        checks.append({
            "id": "readme_install",
            "status": "ok" if has_cmd else "warn",
            "detail": "README starts with install command" if has_cmd else "README top 35 lines lack a one-command install",
        })

    # 2. Cross-OS installer / uninstaller parity
    has_sh = (root / "install.sh").is_file() or (root / "install-macos.sh").is_file()
    has_ps1 = (root / "install.ps1").is_file() or (root / "install-windows.ps1").is_file()
    has_un_sh = (root / "uninstall.sh").is_file() or (root / "uninstall-macos.sh").is_file()
    has_un_ps1 = (root / "uninstall.ps1").is_file() or (root / "uninstall-windows.ps1").is_file()
    if has_sh or has_ps1:
        ok_pair = has_sh and has_ps1 and has_un_sh and has_un_ps1
        detail = f"install(sh={has_sh}, ps1={has_ps1}) uninstall(sh={has_un_sh}, ps1={has_un_ps1})"
        checks.append({"id": "installer_parity", "status": "ok" if ok_pair else "warn", "detail": detail})
    else:
        checks.append({"id": "installer_parity", "status": "ok", "detail": "No shell/ps1 installers present"})

    # 3. Agent instructions with verify/test command
    rule_files = [root / n for n in ("AGENTS.md", "CLAUDE.md", "GEMINI.md") if (root / n).is_file()]
    if not rule_files:
        checks.append({"id": "agent_rules", "status": "warn", "detail": "Missing AGENTS.md / CLAUDE.md / GEMINI.md"})
    else:
        has_verify = any(_VERIFY_RE.search(_read_text(rf)) for rf in rule_files)
        names = ", ".join(rf.name for rf in rule_files)
        checks.append({
            "id": "agent_rules",
            "status": "ok" if has_verify else "warn",
            "detail": f"{names} ({'has' if has_verify else 'missing'} verify/test command)",
        })

    # 4. Tests presence
    has_tests = any((root / d).is_dir() for d in ("tests", "test", "__tests__")) or any(
        root.glob("**/test_*.py")
    )
    checks.append({
        "id": "tests",
        "status": "ok" if has_tests else "warn",
        "detail": "Test directory/files detected" if has_tests else "No tests/ directory or test_*.py files found",
    })

    # 5. .gitignore secret hygiene
    gi = root / ".gitignore"
    if not gi.is_file():
        checks.append({"id": "gitignore_secrets", "status": "warn", "detail": "Missing .gitignore"})
    else:
        gi_txt = _read_text(gi)
        has_env = bool(re.search(r"(?m)^\s*\.env\b", gi_txt))
        checks.append({
            "id": "gitignore_secrets",
            "status": "ok" if has_env else "warn",
            "detail": ".env ignored" if has_env else ".gitignore does not ignore .env",
        })

    # 6. Oversized code files
    big_files: list[str] = []
    for p in root.rglob("*"):
        if any(part in _SKIP_DIRS for part in p.parts) or not p.is_file():
            continue
        if p.suffix.lower() not in _CODE_EXTS:
            continue
        loc = len(_read_text(p).splitlines())
        if loc > max_loc:
            big_files.append(f"{p.relative_to(root).as_posix()} ({loc} LOC)")
    checks.append({
        "id": "oversized_files",
        "status": "warn" if big_files else "ok",
        "detail": (", ".join(sorted(big_files)[:5]) if big_files else f"No code files > {max_loc} LOC"),
    })

    # 7. Version manifest sync
    checks.extend(_version_checks(root))
    return checks


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit repository layout and engineering hygiene.")
    ap.add_argument("path", nargs="?", default=".", help="Repository path (default: .)")
    ap.add_argument("--max-loc", type=int, default=500, help="Warn threshold for code file lines (default: 500)")
    ap.add_argument("--json", action="store_true", help="Emit JSON output.")
    args = ap.parse_args()

    root = Path(args.path).resolve()
    if not root.is_dir():
        sys.exit(f"audit_layout: directory not found: {root}")

    results = audit_repo(root, max_loc=args.max_loc)
    if args.json:
        print(json.dumps({"root": str(root), "checks": results}, indent=2))
    else:
        for c in results:
            tag = c["status"].upper().ljust(4)
            print(f"[{tag}] {c['id']}: {c['detail']}")
    return 1 if any(c["status"] == "fail" for c in results) else 0


if __name__ == "__main__":
    sys.exit(main())
