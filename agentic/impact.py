"""Deterministic impact & contract scanner: importers, test refs, monkeypatches, frozen tests, CI buckets."""
from __future__ import annotations

import ast
import re
from pathlib import Path

_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "dist", "build"}
_FROZEN_TESTS = frozenset({
    "hooks/test_hooks.py",
    "scripts/verify_parity.py",
    "scripts/verify_improvements.py",
    "scripts/verify_7_9.py",
    "scripts/verify_10_15.py",
})
_PATCH_RE = re.compile(r"\bpatch(?:\.object)?\s*\(\s*[\"']?([^,\"')\n]+)")


def _norm_rel(raw: str) -> str:
    p = raw.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/")


def _is_test_file(rel: str) -> bool:
    name = Path(rel).name
    return name.startswith(("test_", "_test_", "verify_"))


def _module_names(targets: list[str]) -> set[str]:
    names: set[str] = set()
    for rel in targets:
        if not rel.endswith(".py"):
            continue
        stem = rel[:-3]
        if stem.endswith("/__init__"):
            stem = stem[:-9]
        dotted = stem.replace("/", ".")
        if dotted:
            names.add(dotted)
            names.add(dotted.rsplit(".", 1)[-1])
    return names


def _imports_any(src: str, mod_names: set[str]) -> bool:
    if not mod_names:
        return False
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in mod_names or alias.name.split(".")[-1] in mod_names:
                    return True
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in mod_names or mod.split(".")[-1] in mod_names:
                return True
            for alias in node.names:
                full = f"{mod}.{alias.name}" if mod else alias.name
                if alias.name in mod_names or full in mod_names:
                    return True
    return False


def _match_tokens(targets: list[str]) -> set[str]:
    toks: set[str] = set()
    for rel in targets:
        toks.add(rel)
        parts = rel.split("/")
        if len(parts) >= 2:
            toks.add("/".join(parts[:2]))
        name = parts[-1]
        if len(name) >= 5 and name not in ("__init__.py", "SKILL.md", "README.md"):
            toks.add(name)
    return toks


def _ci_buckets(repo: Path, targets: list[str]) -> list[str]:
    import sys

    sc_dir = str(repo / "scripts")
    if not (repo / "scripts" / "run_tests.py").is_file():
        return []
    added = False
    if sc_dir not in sys.path:
        sys.path.insert(0, sc_dir)
        added = True
    try:
        import run_tests  # type: ignore

        return list(run_tests.plan_from_files(targets)["buckets"])  # type: ignore[arg-type]
    except (OSError, ImportError, KeyError, ValueError):
        return []
    finally:
        if added and sc_dir in sys.path:
            sys.path.remove(sc_dir)


def analyze_impact(repo: Path, targets: list[str]) -> dict[str, object]:
    """Scans repo .py files for importers, test/frozen-test refs, monkeypatches, and CI buckets."""
    root = repo.resolve()
    norm_targets = [_norm_rel(t) for t in targets if _norm_rel(t)]
    target_set = set(norm_targets)
    mod_names = _module_names(norm_targets)
    mod_pats = [re.compile(rf"(?<![A-Za-z0-9_]){re.escape(mn)}(?![A-Za-z0-9_])") for mn in mod_names]
    ref_toks = _match_tokens(norm_targets)

    importers: list[str] = []
    test_refs: list[str] = []
    frozen_refs: list[str] = []
    monkeypatches: list[dict[str, str]] = []

    for fp in sorted(root.rglob("*.py")):
        rel_parts = fp.relative_to(root).parts
        if any(part in _SKIP_DIRS for part in rel_parts):
            continue
        rel = fp.relative_to(root).as_posix()
        if rel in target_set:
            continue
        src = fp.read_text(encoding="utf-8", errors="replace")
        imported = _imports_any(src, mod_names)
        if imported:
            importers.append(rel)
        if _is_test_file(rel):
            if imported or any(tok in src for tok in ref_toks):
                test_refs.append(rel)
                if rel in _FROZEN_TESTS:
                    frozen_refs.append(rel)
            for m in _PATCH_RE.finditer(src):
                sym = m.group(1).strip()
                if any(pat.search(sym) for pat in mod_pats):
                    monkeypatches.append({"file": rel, "target": sym})

    return {
        "targets": norm_targets,
        "importers": sorted(set(importers)),
        "test_refs": sorted(set(test_refs)),
        "frozen_test_refs": sorted(set(frozen_refs)),
        "monkeypatches": monkeypatches,
        "ci_buckets": _ci_buckets(root, norm_targets),
    }


def format_impact(report: dict[str, object]) -> str:
    lines = [f"Impact for: {', '.join(report['targets'])}"]  # type: ignore[arg-type]
    for key, label in (
        ("ci_buckets", "CI buckets"),
        ("frozen_test_refs", "Frozen test refs"),
        ("importers", "Importers"),
        ("test_refs", "Test refs"),
    ):
        vals = report[key]  # type: ignore[index]
        if vals:
            lines.append(f"  {label}: {', '.join(vals)}")
    mp = report["monkeypatches"]  # type: ignore[assignment]
    if mp:
        lines.append("  Monkeypatches: " + ", ".join(f"{x['file']}->{x['target']}" for x in mp))  # type: ignore[index]
    return "\n".join(lines)
