"""Zip plugins/global for upload to claude.ai, with the manifest at the zip root."""
import zipfile
from pathlib import Path

repo = Path(__file__).resolve().parent.parent
plugin = repo / "plugins" / "global"
out = repo / "dist" / "global-plugin.zip"
out.parent.mkdir(exist_ok=True)

with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(plugin.rglob("*")):
        if f.is_file() and f.name != ".gitkeep":
            z.write(f, f.relative_to(plugin).as_posix())

print(out)
