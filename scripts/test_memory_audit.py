#!/usr/bin/env python3
"""Unit tests for agentic.memory.audit and `agent-memory audit`."""
from __future__ import annotations

import datetime
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.memory import audit_store, write_entry  # noqa: E402


class TestMemoryAudit(unittest.TestCase):
    def test_detects_dups_stale_and_missing_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store = root / "store"
            repo = root / "repo"
            (repo / "scripts").mkdir(parents=True)
            (repo / "scripts" / "real.py").write_text("x = 1\n", encoding="utf-8")

            id_a, _ = write_entry(store, "lesson", "Windows bash stub", "Avoid System32 bash.exe using scripts/real.py helper.", tags_raw="win", scope="global", force=True)
            write_entry(store, "lesson", "Windows bash stub", "Avoid System32 bash.exe using scripts/real.py helper!", tags_raw="win", scope="global", force=True)
            id_pinned, _ = write_entry(store, "pitfall", "Old missing file note", "Check scripts/deleted_old.py before running.", tags_raw="old", scope="global", pinned=True, force=True)
            id_stale, _ = write_entry(store, "fact", "Unused note", "Totally unrelated alpha beta gamma delta.", tags_raw="misc", scope="global", force=True)

            # Backdate id_stale and id_pinned entries > 200 days
            import re

            old_iso = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=220)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            for eid in (id_stale, id_pinned):
                fp = store / "global" / "episodic" / f"{eid.split(':')[1]}.md"
                txt = fp.read_text(encoding="utf-8")
                txt = re.sub(r'created:\s*"[^"]+"', f'created: "{old_iso}"', txt)
                txt = re.sub(r'last_retrieved:\s*"[^"]+"', f'last_retrieved: "{old_iso}"', txt)
                fp.write_text(txt, encoding="utf-8")

            rep = audit_store(store, repo_root=repo, dup_threshold=0.65)
            self.assertEqual(rep["entries"], 4)
            self.assertTrue(any(d["a"] == id_a or d["b"] == id_a for d in rep["near_duplicates"]))
            stale_ids = [s["id"] for s in rep["stale_candidates"]]
            self.assertIn(id_stale, stale_ids)
            self.assertNotIn(id_pinned, stale_ids)
            missing_paths = [r["path"] for r in rep["missing_path_refs"]]
            self.assertIn("scripts/deleted_old.py", missing_paths)
            self.assertNotIn("scripts/real.py", missing_paths)

            res = subprocess.run(
                [sys.executable, "-I", str(REPO / "scripts" / "memory_store.py"), "--store", str(store), "audit", "--repo", str(repo), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(json.loads(res.stdout)["entries"], 4)

    def test_clean_store_negative(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = Path(td) / "store"
            write_entry(store, "decision", "Unique entry", "Single clean item with no references.", tags_raw="ok", scope="global", force=True)
            rep = audit_store(store, repo_root=Path(td))
            self.assertEqual(rep["near_duplicates"], [])
            self.assertEqual(rep["stale_candidates"], [])
            self.assertEqual(rep["missing_path_refs"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
