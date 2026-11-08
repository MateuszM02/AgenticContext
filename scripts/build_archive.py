"""Regenerates .rulesync/skills/memory-archive/references/ from the live AppForge store in memory-engine/store,
leaving out starter entries and preferences, which the global rules already cover. Warns when check-repo or find-repo
differ from their source in the Agensi repo (../Agensi or AGENSI_DIR). install.py runs this before generating.
"""
import json
import os
import re
import shutil
from pathlib import Path

repo = Path(__file__).resolve().parent.parent
skills = repo / ".rulesync" / "skills"
store = repo / "memory-engine" / "store"
refs = skills / "memory-archive" / "references"


def export_archive():
    names = {p.parent.name: json.loads(p.read_text(encoding="utf-8"))["name"]
             for p in store.glob("projects/*/PROJECT.json")}
    index = []
    shutil.rmtree(refs, ignore_errors=True)
    for line in (store / "INDEX.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"- \[(\w+)\] (.*) \| \S+ \| [\d.]+ \| (\S+)$", line)
        if not m or m[1] == "preference":
            continue
        kind, title, rel = m.groups()
        _, front, body = (store / rel).read_text(encoding="utf-8").split("---\n", 2)
        if re.search(r"^tags: \[.*\bstarter\b", front, re.M):
            continue
        created = re.search(r'^created: "?(\d{4}-\d{2}-\d{2})', front, re.M)[1]
        parts = Path(rel).parts
        dest = Path("global" if parts[0] == "global" else names[parts[1]], parts[-1])
        (refs / dest).parent.mkdir(parents=True, exist_ok=True)
        (refs / dest).write_text(f"{kind}, {created}\n{body}", encoding="utf-8", newline="\n")
        index.append(f"- [{kind}] {title} | {dest.as_posix()}")
    head = "# Archive index\n\nGenerated from memory-engine/store by scripts/build-archive.py.\n\n"
    (refs / "INDEX.md").write_text(head + "\n".join(index) + "\n", encoding="utf-8", newline="\n")
    return len(index)


def check_skill_drift():
    source = Path(os.environ.get("AGENSI_DIR", repo.parent / "Agensi")) / "repo-finder" / "skills"
    if not source.is_dir():
        return print(f"skipped drift check: {source} not found")
    for f in sorted(p for p in source.rglob("*") if p.is_file()):
        copy = skills / f.relative_to(source)
        if not copy.is_file() or copy.read_bytes().replace(b"\r\n", b"\n") != f.read_bytes().replace(b"\r\n", b"\n"):
            print(f"WARNING: {copy.relative_to(repo)} differs from {f}; copy it over")


def main():
    print(f"memory-archive: {export_archive()} entries")
    check_skill_drift()


if __name__ == "__main__":
    main()
