"""Regenerates .rulesync/skills/memory-archive/references/ from the live AppForge store in memory-engine/store,
leaving out starter entries and preferences, which the global rules already cover. Warns when check-repo or find-repo
differ from their source in the Agensi repo (../Agensi or AGENSI_DIR). install.py runs this before generating.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

repo = Path(__file__).resolve().parent.parent
if str(repo) not in sys.path:
    sys.path.insert(0, str(repo))

from agentic.common import write_lf  # noqa: E402

skills = repo / ".rulesync" / "skills"
store = repo / "memory-engine" / "store"
refs = skills / "memory-archive" / "references"


def export_archive(store=store, refs=refs):
    index_file = store / "INDEX.md"
    if not index_file.is_file():
        return 0
    names = {p.parent.name: json.loads(p.read_text(encoding="utf-8"))["name"] for p in store.glob("projects/*/PROJECT.json")}
    index = []
    shutil.rmtree(refs, ignore_errors=True)
    for line in index_file.read_text(encoding="utf-8").splitlines():
        m = re.match(r"- \[(\w+)\] (.*) \| \S+ \| [\d.]+(?:\s*\|\s*pinned)? \| (\S+)$", line)
        if not m or m[1] == "preference":
            continue
        kind, title, rel = m.groups()
        raw = (store / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
        parts_md = raw.split("---\n", 2)
        if len(parts_md) != 3:
            continue
        _, front, body = parts_md
        if re.search(r"^tags: \[.*\bstarter\b", front, re.M):
            continue
        m_created = re.search(r'^created: "?(\d{4}-\d{2}-\d{2})', front, re.M)
        created = m_created[1] if m_created else "unknown"
        parts = Path(rel).parts
        dest = Path("global" if parts[0] == "global" else names.get(parts[1], parts[1]), parts[-1])
        (refs / dest).parent.mkdir(parents=True, exist_ok=True)
        write_lf(refs / dest, f"{kind}, {created}\n{body}")
        index.append(f"- [{kind}] {title} | {dest.as_posix()}")
    head = "# Archive index\n\nGenerated from memory-engine/store by scripts/build_archive.py.\n\n"
    refs.mkdir(parents=True, exist_ok=True)
    write_lf(refs / "INDEX.md", head + "\n".join(index) + "\n")
    return len(index)


def check_skill_drift():
    source = Path(os.environ.get("AGENSI_DIR", repo.parent / "Agensi")) / "repo-finder" / "skills"
    if not source.is_dir():
        return print(f"skipped drift check: {source} not found")
    ext_skills = repo / "extensions" / "repos" / "skills"
    base_dir = ext_skills if ext_skills.is_dir() else skills
    for f in sorted(p for p in source.rglob("*") if p.is_file()):
        copy = base_dir / f.relative_to(source)
        if not copy.is_file() or copy.read_bytes().replace(b"\r\n", b"\n") != f.read_bytes().replace(b"\r\n", b"\n"):
            print(f"WARNING: {copy.relative_to(repo)} differs from {f}; copy it over")


def main():
    print(f"memory-archive: {export_archive()} entries")
    check_skill_drift()


if __name__ == "__main__":
    main()
