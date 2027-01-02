#!/usr/bin/env python3
"""Wave 6 offline tests for update_deps, repo_metrics, run_tests, parity/layout/readme auditors, mutation/archive/plugin."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.plugin import builder as plugin_builder, validator as plugin_validator
from scripts import build_archive, mutation_check, run_tests, update_deps


def _load_mod(name: str, rel_path: str):
    path = REPO / rel_path
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _expect_exit(fn, *args, **kwargs) -> None:
    try:
        fn(*args, **kwargs)
    except SystemExit:
        return
    raise AssertionError(f"expected SystemExit from {fn.__name__}")


def test_update_deps() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        data = b"bin-payload"
        sha = hashlib.sha256(data).hexdigest()

        def _fake_dl(*args, **_kw):
            if args[:3] == ("gh", "release", "download"):
                (Path(args[args.index("-D") + 1]) / args[args.index("-p") + 1]).write_bytes(data)

        digests_ok = json.dumps({"assets": [{"name": "rtk-oss-x86_64-pc-windows-msvc.zip", "digest": f"sha256:{sha}"}]})
        with mock.patch.object(update_deps, "out", side_effect=["v1.2.3", digests_ok]), \
                mock.patch.object(update_deps, "run", side_effect=_fake_dl):
            entry, path, _ = update_deps.fetch_tool("rtk", None, root, None)
        assert entry["tag"] == "v1.2.3" and path and path.is_file()

        digests_bad = json.dumps({"assets": [{"name": "rtk-oss-x86_64-pc-windows-msvc.zip", "digest": f"sha256:{'0' * 64}"}]})
        with mock.patch.object(update_deps, "out", return_value=digests_bad), \
                mock.patch.object(update_deps, "run", side_effect=_fake_dl):
            _expect_exit(update_deps.fetch_tool, "rtk", "v1.2.3", root, None)

        with mock.patch.object(update_deps, "out", return_value='{"assets": []}'), \
                mock.patch.object(update_deps, "run", side_effect=_fake_dl):
            entry_nd, _, _ = update_deps.fetch_tool("rtk", "v1.2.4", root, None)
        assert entry_nd["tag"] == "v1.2.4"

        cur_pin = {"tag": "v0.9.0"}
        with mock.patch.object(update_deps, "out", side_effect=subprocess.CalledProcessError(1, "gh")):
            got_e, got_f, got_d = update_deps.fetch_tool("rtk", "v1.0.0", root, cur_pin)
        assert got_e is cur_pin and got_f is None and got_d == {}

        # fetch_rules happy path + offline fallback
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("repo-abc/python/rule.yaml", "rules: []\n")
        with mock.patch.object(update_deps, "out", return_value="abc123def456"), \
                mock.patch.object(update_deps, "run", return_value=mock.Mock(stdout=zbuf.getvalue())):
            rentry, rzip = update_deps.fetch_rules(None, root, None)
        assert rentry["commit"] == "abc123def456" and rzip and rzip.is_file()
        with mock.patch.object(update_deps, "out", side_effect=subprocess.CalledProcessError(1, "gh")):
            assert update_deps.fetch_rules(None, root, rentry) == (rentry, None)

        # verify_native_tools & scan_finds_planted_problems
        fake_exe = root / "rtk"
        fake_exe.write_text("#!/bin/sh\n", encoding="utf-8")
        with mock.patch.object(update_deps, "_install_temp_binary", return_value=fake_exe):
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout="rtk 1.2.3\n", stderr="")):
                update_deps.verify_native_tools({"rtk": fake_exe}, {"rtk": "v1.2.3"})
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout="rtk 0.0.1\n", stderr="")):
                update_deps.verify_native_tools({"rtk": fake_exe}, {"rtk": "v1.2.3"})
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=2, stdout="", stderr="boom")):
                _expect_exit(update_deps.verify_native_tools, {"rtk": fake_exe}, {"rtk": "v1.2.3"})
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1, stdout="AWS secret\nshell=True")):
                assert update_deps.scan_finds_planted_problems({"rtk": fake_exe}, None) is True
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout="clean")):
                assert update_deps.scan_finds_planted_problems({"rtk": fake_exe}, None) is False

        # publish & main(["--keep"]) happy path + rollback on test SystemExit
        fake_repo = root / "repo"
        (fake_repo / "node_modules" / "pkg").mkdir(parents=True)
        (fake_repo / "node_modules" / "pkg" / "index.js").write_text("1", encoding="utf-8")
        (fake_repo / "package-lock.json").write_text("{}\n", encoding="utf-8")
        with mock.patch.object(update_deps, "REPO", fake_repo), \
                mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1)), \
                mock.patch.object(update_deps, "run") as m_run:
            pub = update_deps.publish(root, [rzip])
        assert pub["asset"].startswith("node_modules-") and m_run.call_count == 2

        (fake_repo / "deps.json").write_text(json.dumps({"tools": {}, "opengrep_rules": rentry}), encoding="utf-8")
        with mock.patch.object(update_deps, "REPO", fake_repo), \
                mock.patch.object(sys, "argv", ["update_deps.py", "--keep"]), \
                mock.patch.object(update_deps, "fetch_tool", return_value=(None, None, {})), \
                mock.patch.object(update_deps, "fetch_rules", return_value=(rentry, rzip)), \
                mock.patch.object(update_deps, "test"), \
                mock.patch.object(update_deps, "publish", return_value=pub):
            update_deps.main()
        assert json.loads((fake_repo / "deps.json").read_text(encoding="utf-8"))["release"] == "deps"
        with mock.patch.object(update_deps, "REPO", fake_repo), \
                mock.patch.object(sys, "argv", ["update_deps.py", "--keep"]), \
                mock.patch.object(update_deps, "fetch_tool", return_value=(None, None, {})), \
                mock.patch.object(update_deps, "fetch_rules", return_value=(rentry, None)), \
                mock.patch.object(update_deps, "test", side_effect=SystemExit("boom")), \
                mock.patch.object(update_deps, "run") as m_git, \
                mock.patch.object(update_deps, "ensure_node_modules") as m_nm:
            _expect_exit(update_deps.main)
            m_git.assert_called_once()
            m_nm.assert_called_once()


def test_repo_metrics() -> None:
    rm = _load_mod("_ac_w6_repo_metrics", ".rulesync/skills/upgrade-loop/scripts/repo_metrics.py")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout="5 passed\n", stderr="")):
            assert rm._run_test_cmd(root, "pytest")["tests_passed"] == 5
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="Ran 3 tests in 0.1s")):
            assert rm._run_test_cmd(root, "echo ok && echo ok")["tests_passed"] == 3
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1, stdout="Ran 3 tests", stderr="")):
            assert rm._run_test_cmd(root, "pytest")["tests_passed"] == 0
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("pytest", 600)):
            assert rm._run_test_cmd(root, "pytest")["test_exit"] == 124

        with mock.patch.object(rm, "_find_layout_auditor", return_value=None):
            assert rm._run_layout_audit(root)["layout_warns"] == ["audit_layout_missing"]
        fake_aud = root / "audit.py"
        fake_aud.write_text("", encoding="utf-8")
        with mock.patch.object(rm, "_find_layout_auditor", return_value=fake_aud):
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout="not-json")):
                assert rm._run_layout_audit(root)["layout_warns"] == ["audit_layout_error"]
            payload = json.dumps({"checks": [{"id": "w1", "status": "warn"}, {"id": "f1", "status": "fail"}]})
            with mock.patch.object(subprocess, "run", return_value=mock.Mock(stdout=payload)):
                got = rm._run_layout_audit(root)
                assert got["layout_warns"] == ["w1"] and got["layout_fails"] == ["f1"]

        assert rm._git_info(root)["git_dirty"] is None
        git_dir = root / "g"
        git_dir.mkdir()
        (git_dir / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
        subprocess.run(["git", "init", "-q", str(git_dir)], check=True)
        subprocess.run(["git", "-C", str(git_dir), "add", "a.py"], check=True)
        subprocess.run(["git", "-C", str(git_dir), "commit", "-qm", "init"], env=env, check=True)
        gi = rm._git_info(git_dir)
        assert gi["git_commit"] and gi["git_dirty"] is False

        for bad_args in ((root / "missing", {}), (git_dir, {"src_subdir": ".."})):
            try:
                rm.collect_metrics(bad_args[0], **bad_args[1])
                raise AssertionError("expected ValueError")
            except ValueError:
                pass
        assert rm.main([str(root / "missing")]) == 1
        snap_a, snap_b = root / "a.json", root / "b.json"
        assert rm.main([str(git_dir), "--out", str(snap_a)]) == 0
        b_data = json.loads(snap_a.read_text(encoding="utf-8"))
        b_data.update({"tests_passed": 5, "avg_sec": 1.25, "git_dirty": True, "layout_warns": ["w"], "label": "b"})
        snap_b.write_text(json.dumps(b_data), encoding="utf-8")
        a_data = json.loads(snap_a.read_text(encoding="utf-8"))
        a_data.update({"tests_passed": 2, "avg_sec": 2.5, "git_dirty": False, "layout_warns": [], "label": "a"})
        snap_a.write_text(json.dumps(a_data), encoding="utf-8")
        diff_md = rm.compare_snapshots(a_data, b_data)
        assert "(better)" in diff_md and "changed" in diff_md and "`layout_warns`" in diff_md
        assert rm.main(["--compare", str(snap_a), str(snap_b)]) == 0


def test_run_tests_edges() -> None:
    assert run_tests._parse_buckets("hooks, modular") == ["hooks", "modular"]
    try:
        run_tests._parse_buckets("hooks, nonexistent")
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        assert "nonexistent" in str(exc)

    with mock.patch.object(run_tests, "_git_lines", side_effect=[["a.py"], ["b.py"]]):
        assert run_tests.changed_files_local() == ["a.py", "b.py"]
    with mock.patch.object(run_tests, "_git_lines", return_value=None):
        assert run_tests.changed_files_local() is None

    assert run_tests._execute_buckets([]) == 0
    with mock.patch.object(run_tests, "run_bucket", return_value=[("t1", False)]):
        assert run_tests._execute_buckets(["hooks"]) == 1
    with mock.patch.object(run_tests, "_execute_buckets", return_value=0) as m_exec:
        assert run_tests.main(["--buckets", "hooks"]) == 0
        assert run_tests.main(["--all"]) == 0
        with mock.patch.object(run_tests, "changed_files_local", return_value=["README.md"]):
            assert run_tests.main(["--changed"]) == 0
        assert m_exec.call_count == 3


def test_parity_layout_readme() -> None:
    cp = _load_mod("_ac_w6_parity", "extensions/cross-os-ci/skills/cross-os-cli-kit/scripts/check_cli_parity.py")
    al = _load_mod("_ac_w6_layout", ".rulesync/skills/repo-architect/scripts/audit_layout.py")
    ar = _load_mod("_ac_w6_readme", ".rulesync/skills/readme-craft/scripts/audit_readme.py")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        assert cp.main([str(root / "nope")]) == 2
        (root / "VERSION").write_text("badver\n", encoding="utf-8")
        (root / "pyproject.toml").write_text('[project]\nname = "demo"\nversion = "1.0.0"\n', encoding="utf-8")
        (root / "package.json").write_text("{bad", encoding="utf-8")
        (root / "src" / "pkg").mkdir(parents=True)
        (root / "src" / "pkg" / "__init__.py").write_text('__version__ = "2.0.0"\n', encoding="utf-8")
        v_issues = cp.check_versions(root)
        assert any("invalid semver" in x for x in v_issues) and any("mismatch" in x for x in v_issues)
        (root / "VERSION").write_text("1.0.0\n", encoding="utf-8")
        (root / "CHANGELOG.md").write_text("# Log\n", encoding="utf-8")
        assert any("CHANGELOG" in x for x in cp.check_versions(root))
        (root / "install.sh").write_bytes(b"\xef\xbb\xbf#!/bin/sh\r\n")
        (root / "completions").mkdir()
        (root / "completions" / "_demo").write_bytes(b"#compdef demo\necho $words[CURRENT]\n")
        s_issues = cp.check_shell_and_completions(root)
        assert any("BOM" in x for x in s_issues) and any("CRLF" in x for x in s_issues) and any("zsh" in x for x in s_issues)
        assert cp.main([str(root)]) == 1
        clean = root / "clean"
        clean.mkdir()
        assert cp.main([str(clean)]) == 0

        # audit_layout
        lay = root / "lay"
        lay.mkdir()
        (lay / "install.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (lay / "package.json").write_text('{"version": "1.0.0"}', encoding="utf-8")
        (lay / "plugin.json").write_text('{"version": "2.0.0"}', encoding="utf-8")
        (lay / "big.py").write_text("x = 1\n" * 6, encoding="utf-8")
        res_lay = al.audit_repo(lay, max_loc=3)
        by_id = {c["id"]: c["status"] for c in res_lay}
        assert by_id["readme"] == "fail" and by_id["installer_parity"] == "warn"
        assert by_id["agent_rules"] == "warn" and by_id["oversized_files"] == "warn" and by_id["version_sync"] == "warn"
        with mock.patch.object(sys, "argv", ["audit_layout.py", str(lay), "--json", "--max-loc", "3"]):
            assert al.main() == 1

        # audit_readme
        rm_dir = root / "rm"
        rm_dir.mkdir()
        assert ar.main([str(rm_dir / "missing.md")]) == 2
        (rm_dir / "dtd.svg").write_text("<!DOCTYPE svg><svg></svg>", encoding="utf-8")
        (rm_dir / "bad.svg").write_text("<svg><unclosed>", encoding="utf-8")
        (rm_dir / "unsafe.svg").write_text("<svg><script>x()</script></svg>", encoding="utf-8")
        assert "DTD" in ar._audit_svg(rm_dir / "dtd.svg")[0]
        assert "invalid SVG" in ar._audit_svg(rm_dir / "bad.svg")[0]
        ui = ar._audit_svg(rm_dir / "unsafe.svg")
        assert any("viewBox" in x for x in ui) and any("script" in x for x in ui) and any("<title>" in x for x in ui)
        leaked = "/" + "Users" + "/realperson/secret"
        rd_text = (
            "# Title\n## \U0001F680 One\n## \U0001F680 Two\n## \U0001F680 Three\n"
            "seamless robust innovative TODO: fix " + leaked + "\n"
            "![](missing.png) <img src=\"dtd.svg\">\n[bad](#nope) [rel](no.md)\n" + ("line\n" * 125)
        )
        rd = rm_dir / "README.md"
        rd.write_text(rd_text, encoding="utf-8")
        rep = ar.audit_readme(rd, require_quickstart=True)
        assert rep["status"] == "fail" and rep["errors"] and len(rep["warnings"]) >= 3
        assert ar.main([str(rd), "--json"]) == 1
        ok_rd = rm_dir / "OK.md"
        ok_rd.write_text("# Clean\nShort readme.\n", encoding="utf-8")
        assert ar.main([str(ok_rd)]) == 0


def test_mutation_archive_plugin() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        tgt = root / "m.py"
        tgt.write_text("a = 1\nb = 2\n", encoding="utf-8")
        for line_no, snip in ((0, "a"), (1, "missing")):
            try:
                mutation_check.run_mutation(tgt, line_no, snip, "x", "pytest")
                raise AssertionError("expected ValueError")
            except ValueError:
                pass
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1)):
            assert mutation_check.main(["--target", str(tgt), "--line", "1", "--replace", "1=2", "--test-cmd", "pytest"]) == 0
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0)):
            assert mutation_check.main(["--target", str(tgt), "--line", "1", "--replace", "1=2", "--test-cmd", "pytest"]) == 1

        # build_archive
        store, refs = root / "store", root / "refs"
        assert build_archive.export_archive(store, refs) == 0
        (store / "global" / "semantic").mkdir(parents=True)
        (store / "projects" / "pk1" / "semantic").mkdir(parents=True)
        (store / "projects" / "pk1" / "PROJECT.json").write_text('{"name": "Demo"}', encoding="utf-8")
        (store / "global" / "semantic" / "m1.md").write_text('---\ntags: [tech]\ncreated: "2026-01-02"\n---\nBody\n', encoding="utf-8")
        (store / "global" / "semantic" / "m2.md").write_text("---\ntags: [starter]\n---\nSkip\n", encoding="utf-8")
        (store / "projects" / "pk1" / "semantic" / "m3.md").write_text("no fm", encoding="utf-8")
        (store / "INDEX.md").write_text(
            "- [fact] Keep | 2026-01-02 | 0.9 | global/semantic/m1.md\n"
            "- [preference] Skip | 2026-01-02 | 0.9 | global/semantic/m1.md\n"
            "- [fact] Starter | 2026-01-02 | 0.9 | global/semantic/m2.md\n"
            "- [fact] BadFM | 2026-01-02 | 0.9 | projects/pk1/semantic/m3.md\n",
            encoding="utf-8",
        )
        assert build_archive.export_archive(store, refs) == 1
        fake_src = root / "agensi" / "repo-finder" / "skills"
        (fake_src / "sk").mkdir(parents=True)
        (fake_src / "sk" / "a.md").write_text("new", encoding="utf-8")
        with mock.patch.dict(os.environ, {"AGENSI_DIR": str(root / "missing")}):
            build_archive.check_skill_drift()
        with mock.patch.dict(os.environ, {"AGENSI_DIR": str(root / "agensi")}):
            build_archive.check_skill_drift()

        # plugin validator & builder
        pdir = root / "plug"
        pdir.mkdir()
        assert "missing" in plugin_validator.validate_plugin(pdir, run_agy_cli=False)[0]
        (pdir / "plugin.json").write_text("{bad", encoding="utf-8")
        assert "invalid plugin.json" in plugin_validator.validate_plugin(pdir, run_agy_cli=False)[0]
        (pdir / "plugin.json").write_text("[]", encoding="utf-8")
        assert "must be a JSON object" in plugin_validator.validate_plugin(pdir, run_agy_cli=False)[0]
        (pdir / "plugin.json").write_text(json.dumps({
            "name": "Bad_Name", "description": " ", "extra": 1, "suggestedPrompts": ["1", "2", "3", "4"],
        }), encoding="utf-8")
        (pdir / "rules").mkdir()
        (pdir / "rules" / "AGENTS.md").write_text("---\nx: 1\n---\n" + ("a" * 25000), encoding="utf-8")
        (pdir / "skills" / "s1").mkdir(parents=True)
        (pdir / "skills" / "s2").mkdir(parents=True)
        (pdir / "skills" / "s2" / "SKILL.md").write_text(f"---\nname: s2\ndescription: {'d' * 310}\n---\n", encoding="utf-8")
        (pdir / "agents").mkdir()
        (pdir / "agents" / "a.md").write_text("---\nname: a\n---\n", encoding="utf-8")
        (pdir / "hooks.json").write_text(json.dumps({"h": {"Bogus": [], "Stop": [{}], "PreToolUse": [{"hooks": []}]}}), encoding="utf-8")
        (pdir / "mcp_config.json").write_text('{"mcpServers": []}', encoding="utf-8")
        errs = plugin_validator.validate_plugin(pdir, run_agy_cli=False)
        assert len(errs) >= 10
        (pdir / "plugin.json").write_text(json.dumps({"name": "ok-plug", "description": "ok"}), encoding="utf-8")
        for sub in ("rules", "skills", "agents", "hooks.json", "mcp_config.json"):
            p = pdir / sub
            if p.is_dir():
                import shutil
                shutil.rmtree(p)
            elif p.exists():
                p.unlink()
        with mock.patch("shutil.which", return_value="/bin/agy"), \
                mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=1, stderr="bad", stdout="")):
            assert any("agy plugin validate failed" in e for e in plugin_validator.validate_plugin(pdir, run_agy_cli=True))

        # builder
        built = plugin_builder.build_plugin(root / "built", include_mcp=True)
        assert (built / "plugin.json").is_file() and (built / "mcp_config.json").is_file()
        assert plugin_validator.validate_plugin(built, run_agy_cli=False) == []
        tmpl = root / "ag.md"
        tmpl.write_text("---\nname: demo\ndescription: d\nantigravity-ide:\n  model: flash\n---\nbody\n", encoding="utf-8")
        assert "model: flash" in plugin_builder.build_agent_markdown(tmpl)


def main() -> int:
    tests = (test_update_deps, test_repo_metrics, test_run_tests_edges, test_parity_layout_readme, test_mutation_archive_plugin)
    for fn in tests:
        fn()
        print(f"ok {fn.__name__}")
    print(f"\nMaintainer & auditor wave 6 tests passed ({len(tests)} suites).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
