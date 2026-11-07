"""Build plugins/global for upload to claude.ai.

1. Regenerates skills/memory-archive/references/ from the live AppForge store in memory-engine/store, leaving out
   starter entries and preferences, which global-rules.md already covers.
2. Warns when check-repo or find-repo differ from their source in the Agensi repo (../Agensi or AGENSI_DIR).
3. Writes dist/global-plugin.zip with the manifest at the zip root.

With --open it also opens the claude.ai plugins page and shows the zip in Explorer, ready to drag in. claude.ai has no
upload API for personal plugins, so that last step stays manual.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import webbrowser
import zipfile
from pathlib import Path

repo = Path(__file__).resolve().parent.parent
plugin = repo / "plugins" / "global"
store = repo / "memory-engine" / "store"
refs = plugin / "skills" / "memory-archive" / "references"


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
    head = "# Archive index\n\nGenerated from memory-engine/store by local/build-plugin.py.\n\n"
    (refs / "INDEX.md").write_text(head + "\n".join(index) + "\n", encoding="utf-8", newline="\n")
    return len(index)


def check_skill_drift():
    source = Path(os.environ.get("AGENSI_DIR", repo.parent / "Agensi")) / "repo-finder" / "skills"
    if not source.is_dir():
        return print(f"skipped drift check: {source} not found")
    for f in sorted(p for p in source.rglob("*") if p.is_file()):
        copy = plugin / "skills" / f.relative_to(source)
        if not copy.is_file() or copy.read_bytes().replace(b"\r\n", b"\n") != f.read_bytes().replace(b"\r\n", b"\n"):
            print(f"WARNING: {copy.relative_to(repo)} differs from {f}; copy it over before uploading")


def build_zip():
    out = repo / "dist" / "global-plugin.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(plugin.rglob("*")):
            if f.is_file() and f.name != ".gitkeep":
                z.write(f, f.relative_to(plugin).as_posix())
    return out


print(f"memory-archive: {export_archive()} entries")
check_skill_drift()
zip_path = build_zip()
print(zip_path)
if "--open" in sys.argv:
    webbrowser.open("https://claude.ai/customize/plugins")
    if os.name == "nt":
        subprocess.run(["explorer", f"/select,{zip_path}"])
    print("Upload the selected zip under My Uploads; it replaces the plugin with the same name.")
