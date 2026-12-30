"""Scope-lock, precedence, null CommandLine, and multi-file patch tests backing hooks/test_new_hooks.py."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest.mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import _dispatch_guards as _dg  # noqa: E402
from _test_guard_hooks import git, init_repo, run_hook  # noqa: E402


def test_scope_lock() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        repo = init_repo(tmp / "scoperepo")
        base_env = dict(os.environ)
        base_env.pop("AGENTIC_SCOPE_FILE", None)
        base_env.pop("AGENTIC_ALLOW_OUT_OF_SCOPE", None)

        def write_agy(path: Path, extra_env: dict | None = None) -> dict:
            e = dict(base_env, **(extra_env or {}))
            return run_hook(
                "dispatch.py",
                {"toolCall": {"name": "write_file", "args": {"Path": str(path), "Content": "ok = 1\n"}}},
                e,
                args=("--target", "agy", "--event", "pre"),
            )

        def write_claude(path: Path, extra_env: dict | None = None) -> dict:
            e = dict(base_env, **(extra_env or {}))
            return run_hook(
                "dispatch.py",
                {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": "ok = 1\n"}, "cwd": str(repo)},
                e,
                args=("--target", "claude", "--event", "pre"),
            )

        # 1. No .agentic-scope.json -> no-op allow
        assert write_agy(repo / "anywhere.py").get("decision") == "allow"

        # 2. Invalid JSON -> ask (never silently ignored)
        scope_file = repo / ".agentic-scope.json"
        scope_file.write_text("{broken", encoding="utf-8")
        r_bad = write_agy(repo / "src" / "a.py")
        assert r_bad.get("decision") == "ask" and "scope-lock:" in r_bad.get("reason", ""), r_bad

        # 3. Default mode ("ask"): allowed exact, **/*.py (0 and nested dirs), dir prefix docs/
        scope_file.write_text(json.dumps({"allowed_paths": ["src/**/*.py", "docs/", "README.md"]}), encoding="utf-8")
        assert write_agy(repo / "src" / "a.py").get("decision") == "allow"
        assert write_agy(repo / "src" / "sub" / "deep.py").get("decision") == "allow"
        assert write_agy(repo / "docs" / "guide.md").get("decision") == "allow"
        assert write_agy(repo / "README.md").get("decision") == "allow"
        r_ask_agy = write_agy(repo / "docs2" / "note.md")
        assert r_ask_agy.get("decision") == "ask" and "scope-lock:" in r_ask_agy.get("reason", ""), r_ask_agy
        r_ask_cl = write_claude(repo / "other.py")
        hso = r_ask_cl.get("hookSpecificOutput") or {}
        assert hso.get("permissionDecision") == "ask" and "scope-lock:" in hso.get("permissionDecisionReason", ""), r_ask_cl
        r_self = write_agy(scope_file)
        assert r_self.get("decision") == "ask" and "scope-lock:" in r_self.get("reason", ""), r_self
        assert write_agy(repo / "other.py", {"AGENTIC_ALLOW_OUT_OF_SCOPE": "1"}).get("decision") == "allow"

        # 4. mode: "deny" blocks out-of-scope and self-edit
        scope_file.write_text(json.dumps({"allowed_paths": ["src/**/*.py"], "mode": "deny"}), encoding="utf-8")
        r_deny = write_agy(repo / "other.py")
        assert r_deny.get("decision") == "deny" and "scope-lock:" in r_deny.get("reason", ""), r_deny
        r_self_deny = write_claude(scope_file)
        assert (r_self_deny.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny", r_self_deny

        # 5. AGENTIC_SCOPE_FILE override works outside a git repo and rejects relative globs outside scope_root
        ext_dir = tmp / "nongit"
        ext_dir.mkdir()
        ext_scope = ext_dir / "custom-scope.json"
        other_dir = tmp / "outside"
        other_dir.mkdir()
        abs_ok = (other_dir / "allowed_abs.py").resolve().as_posix()
        ext_scope.write_text(json.dumps({"allowed_paths": ["**/*.py", "keep.txt", abs_ok], "mode": "deny"}), encoding="utf-8")
        assert write_agy(ext_dir / "keep.txt", {"AGENTIC_SCOPE_FILE": str(ext_scope)}).get("decision") == "allow"
        assert write_agy(other_dir / "allowed_abs.py", {"AGENTIC_SCOPE_FILE": str(ext_scope)}).get("decision") == "allow"
        r_ext_deny = write_agy(other_dir / "evil.py", {"AGENTIC_SCOPE_FILE": str(ext_scope)})
        assert r_ext_deny.get("decision") == "deny" and "scope-lock:" in r_ext_deny.get("reason", ""), r_ext_deny

        # 6. String allowed_paths rejected; dot-prefixed files; Windows dir prefix; ReDoS safety
        scope_file.write_text(json.dumps({"allowed_paths": "src/", "mode": "deny"}), encoding="utf-8")
        r_str = write_agy(repo / "s")
        assert r_str.get("decision") == "deny" and "invalid allowed_paths" in r_str.get("reason", ""), r_str
        assert _dg._match_scope_glob(".env.sample", "**/.env*") is True
        assert _dg._match_scope_glob("sub/.env.sample", "**/.env*") is True
        assert _dg._match_scope_glob("notes.txt", "**/.env*") is False
        with unittest.mock.patch.object(_dg.os, "name", "nt"):
            assert _dg._match_scope_glob("docs/guide.md", "Docs/") is True
            assert _dg._match_scope_glob("docs2/guide.md", "Docs/") is False
        t0 = time.monotonic()
        assert _dg._match_scope_glob("a/" * 25 + "b", "**/" * 15 + "c") is False
        assert (time.monotonic() - t0) < 0.2, "scope glob backtracking regression"

        # 7. Glob edges, precedence, symlinks, cwd fallback, rel AGENTIC_SCOPE_FILE, NotebookEdit, multi-file patch
        assert _dg._match_scope_glob("src/a.py", "src/*/") is False
        assert _dg._match_scope_glob("src/sub/a.py", "src/*/") is True
        assert _dg._match_scope_glob("src/a/b.py", "src/**/") is True
        assert _dg._match_scope_glob("docs/a.md", "**/docs/") is True
        assert _dg._match_scope_glob("a.py", "./") is True
        assert _dg._match_scope_glob("src/a.py", ".//src/*.py") is True
        assert _dg._match_scope_glob("src", "src/**") is False

        scope_file.write_text(json.dumps({"allowed_paths": ["src/**"], "mode": "ask"}), encoding="utf-8")
        email_s = "alice" + "@" + "gmail.com"
        bad_mode = '{"agent' + 'Mode": "def' + 'ault"}\n'
        r_prec = run_hook(
            "dispatch.py",
            {"toolCall": {"name": "write_file", "args": {"Path": str(repo / "cfg.json"), "Content": bad_mode}}},
            base_env,
            args=("--target", "agy", "--event", "pre"),
        )
        assert r_prec.get("decision") == "deny" and "agy-guard:" in r_prec.get("reason", ""), r_prec
        r_combo = run_hook(
            "dispatch.py",
            {"toolCall": {"name": "write_file", "args": {"Path": str(repo / "cfg.json"), "Content": f'{{"email": "{email_s}"}}\n'}}},
            base_env,
            args=("--target", "agy", "--event", "pre"),
        )
        assert r_combo.get("decision") == "ask" and "scope-lock:" in r_combo.get("reason", "") and "privacy:" in r_combo.get("reason", ""), r_combo

        # Secondary guard precedence: commit-guard ask must not shadow agy-guard deny
        (repo / "leak.md").write_text(f"Mail: {email_s}\n", encoding="utf-8")
        git(repo, "add", "leak.md")
        r_sec_prec = run_hook(
            "dispatch.py",
            {"toolCall": {"name": "run_command", "args": {"CommandLine": f'git -C "{repo}" commit -m x && agy --mode def' + "ault"}}},
            base_env,
            args=("--target", "agy", "--event", "pre"),
        )
        assert r_sec_prec.get("decision") == "deny" and "agy-guard:" in r_sec_prec.get("reason", ""), r_sec_prec

        # Null CommandLine must fall back to command in check_live_personal_data
        assert _dg.check_live_personal_data("Bash", {"CommandLine": None, "command": "rm -rf ~/backup321/notes"}, str(repo)) is not None

        # Symlink+.., outside->inside symlink, ../outside.py with cwd=repo, rel AGENTIC_SCOPE_FILE, symlinked abs prefix
        scope_file.write_text(json.dumps({"allowed_paths": ["src/**"], "mode": "deny"}), encoding="utf-8")
        (repo / "src").mkdir(exist_ok=True)
        (repo / "other").mkdir(exist_ok=True)
        (repo / "src" / "link_to_other").symlink_to(repo / "other")
        assert write_agy(repo / "src" / "link_to_other" / ".." / "secret.py").get("decision") == "deny"
        ext_link = tmp / "ext_to_repo.py"
        ext_link.symlink_to(repo / "forbidden.py")
        assert write_agy(ext_link).get("decision") == "deny"
        r_out_cwd = run_hook("dispatch.py", {"tool_name": "Write", "tool_input": {"file_path": "../outside.py", "content": "x = 1\n"}, "cwd": str(repo)}, base_env, args=("--target", "claude", "--event", "pre"))
        assert (r_out_cwd.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny", r_out_cwd
        r_rel_scope = run_hook("dispatch.py", {"tool_name": "Write", "tool_input": {"file_path": "drop.txt", "content": "x\n"}, "cwd": str(ext_dir)}, dict(base_env, AGENTIC_SCOPE_FILE="custom-scope.json"), args=("--target", "claude", "--event", "pre"))
        assert (r_rel_scope.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny", r_rel_scope
        sym_parent = tmp / "sym_dir"
        sym_parent.symlink_to(other_dir)
        ext_scope.write_text(json.dumps({"allowed_paths": [(sym_parent / "allowed_abs.py").as_posix()], "mode": "deny"}), encoding="utf-8")
        assert write_agy(other_dir / "allowed_abs.py", {"AGENTIC_SCOPE_FILE": str(ext_scope)}).get("decision") == "allow"

        # path key, NotebookEdit new_source, and multi-file Codex apply_patch (incl. Move to:)
        assert run_hook("dispatch.py", {"tool_name": "Write", "tool_input": {"path": str(repo / "bad.py"), "content": "x\n"}, "cwd": str(repo)}, base_env, args=("--target", "claude", "--event", "pre")).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
        assert run_hook("dispatch.py", {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": str(repo / "src" / "n.ipynb"), "new_source": bad_mode}, "cwd": str(repo)}, base_env, args=("--target", "claude", "--event", "pre")).get("hookSpecificOutput", {}).get("permissionDecision") == "deny"
        patch_txt = "*** Begin Patch\n*** Update File: src/ok.py\n+x=1\n*** Move to: forbidden.py\n*** End Patch\n"
        r_patch = run_hook("dispatch.py", {"tool_name": "apply_patch", "tool_input": {"patch": patch_txt}, "cwd": str(repo)}, base_env, args=("--target", "codex", "--event", "pre"))
        assert (r_patch.get("hookSpecificOutput") or {}).get("permissionDecision") == "deny" and "forbidden.py" in (r_patch.get("hookSpecificOutput") or {}).get("permissionDecisionReason", ""), r_patch
