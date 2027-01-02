#!/usr/bin/env python3
"""Offline tests for Wave 7: stdio JSON-RPC MCP server, dynamic extension gating, VS Code mcp.json."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from agentic.extensions.manager import install_extensions, remove_extensions, set_installed_extensions  # noqa: E402
from agentic.mcp_server import handle_request  # noqa: E402
from agentic.tools_mgr import _parse_jsonc, _vscode_mcp_files, list_tools, set_tool_state  # noqa: E402


def _rpc(method: str, params: dict | None = None, msg_id: int | None = 1) -> dict:
    msg: dict = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    if msg_id is not None:
        msg["id"] = msg_id
    return msg


def test_stdio_subprocess_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        set_installed_extensions(home, ["mcp-bridge"])
        reqs = [
            _rpc("initialize", {"protocolVersion": "2024-11-05"}, 1),
            _rpc("notifications/initialized", None, None),
            _rpc("ping", None, 2),
            _rpc("nonexistent/method", None, 3),
        ]
        payload = "\n".join(json.dumps(r) for r in reqs) + "\n"
        env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "APPFORGE_MEMORY_DIR": str(home / "mem")}
        proc = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "mcp", "serve", "--home", str(home)],
            input=payload,
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        assert len(lines) == 3, f"expected 3 responses (no notification reply), got {lines}"
        r_init, r_ping, r_err = (json.loads(ln) for ln in lines)
        assert r_init["result"]["serverInfo"]["name"] == "agentic-context"
        assert r_init["result"]["capabilities"] == {"tools": {}, "resources": {}}
        assert r_ping["result"] == {}
        assert r_err["error"]["code"] == -32601

        # Negative case: mcp serve fails cleanly when mcp-bridge is not installed
        other = Path(td) / "noext"
        other.mkdir()
        r_block = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "mcp", "serve", "--home", str(other)],
            input="",
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert r_block.returncode == 2 and "ext install mcp-bridge" in r_block.stderr

        # Content-Length framed stdio roundtrip + malformed JSON line recovery + --no-ext-check
        body_init = json.dumps(_rpc("ping", None, 10)).encode("utf-8")
        body_ok = json.dumps(_rpc("ping", None, 11)).encode("utf-8")
        framed_in = (
            f"Content-Length: {len(body_init)}\r\n\r\n".encode("ascii") + body_init
            + b"{bad json\n"
            + f"Content-Length: {len(body_ok)}\r\n\r\n".encode("ascii") + body_ok
        )
        r_framed = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "mcp", "serve", "--home", str(other), "--no-ext-check"],
            input=framed_in,
            capture_output=True,
            env=env,
            check=False,
        )
        assert r_framed.returncode == 0, r_framed.stderr
        assert b"Content-Length:" in r_framed.stdout and b'"id": 10' in r_framed.stdout and b'"id": 11' in r_framed.stdout
        assert b"-32700" in r_framed.stdout and b"parse error" in r_framed.stderr

        # Framed malformed JSON must return a framed Content-Length -32700 response
        bad_body = b"{not-json"
        framed_bad = f"Content-Length: {len(bad_body)}\r\n\r\n".encode("ascii") + bad_body
        r_fbad = subprocess.run(
            [sys.executable, "-I", str(REPO / "scripts" / "agentic_cli.py"), "mcp", "serve", "--home", str(other), "--no-ext-check"],
            input=framed_bad,
            capture_output=True,
            env=env,
            check=False,
        )
        assert r_fbad.returncode == 0
        assert r_fbad.stdout.startswith(b"Content-Length:") and b"-32700" in r_fbad.stdout


def test_dynamic_extension_tool_gating() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        set_installed_extensions(home, ["mcp-bridge"])
        r0 = handle_request(_rpc("tools/list", None, 1), home=home)
        assert r0 is not None
        names0 = {t["name"] for t in r0["result"]["tools"]}
        assert "memory_recall" in names0 and "memory_write" in names0 and "memory_consolidate" in names0
        assert "repo_tree" not in names0 and "skill_search" not in names0 and "browser_open" not in names0

        set_installed_extensions(home, ["mcp-bridge", "repos"])
        r1 = handle_request(_rpc("tools/list", None, 2), home=home)
        names1 = {t["name"] for t in r1["result"]["tools"]}
        assert "repo_tree" in names1 and "repo_read_file" in names1
        assert "skill_search" not in names1

        set_installed_extensions(home, ["mcp-bridge", "repos", "skills-hub"])
        r2 = handle_request(_rpc("tools/list", None, 3), home=home)
        names2 = {t["name"] for t in r2["result"]["tools"]}
        assert "skill_search" in names2 and "skill_install" in names2 and "repo_tree" in names2

        # Calling a disabled tool returns JSON-RPC -32602
        r_bad = handle_request(_rpc("tools/call", {"name": "browser_open", "arguments": {"url": "https://example.com"}}, 4), home=home)
        assert r_bad is not None and r_bad["error"]["code"] == -32602


def test_memory_tools_and_resources() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        mem_dir = home / "mem"
        old = os.environ.get("APPFORGE_MEMORY_DIR")
        os.environ["APPFORGE_MEMORY_DIR"] = str(mem_dir)
        try:
            set_installed_extensions(home, ["mcp-bridge"])
            rw = handle_request(
                _rpc("tools/call", {"name": "memory_write", "arguments": {"kind": "lesson", "title": "Prefer atomic writes", "body": "Always fsync before os.replace", "scope": "global"}}, 1),
                home=home,
            )
            assert rw is not None and rw["result"]["isError"] is False
            data_w = json.loads(rw["result"]["content"][0]["text"])
            assert data_w["id"].startswith("global:mem_")

            rr = handle_request(_rpc("tools/call", {"name": "memory_recall", "arguments": {"query": "atomic fsync"}}, 2), home=home)
            hits = json.loads(rr["result"]["content"][0]["text"])
            assert len(hits) == 1 and hits[0]["title"] == "Prefer atomic writes"

            rs = handle_request(_rpc("tools/call", {"name": "memory_stats", "arguments": {}}, 3), home=home)
            stats = json.loads(rs["result"]["content"][0]["text"])
            assert stats["entries"] == 1

            # Negative case: secret rejected as MCP tool error (server stays alive)
            rsec = handle_request(
                _rpc("tools/call", {"name": "memory_write", "arguments": {"title": "Leak", "body": "ghp_" + "A" * 36, "scope": "global"}}, 4),
                home=home,
            )
            assert rsec is not None and rsec["result"]["isError"] is True

            # Resources list and read
            rl = handle_request(_rpc("resources/list", None, 5), home=home)
            uris = {r["uri"] for r in rl["result"]["resources"]}
            assert uris == {"agentic://memory/index", "agentic://memory/format"}
            r_idx = handle_request(_rpc("resources/read", {"uri": "agentic://memory/index"}, 6), home=home)
            assert "Prefer atomic writes" in r_idx["result"]["contents"][0]["text"]
            r_fmt = handle_request(_rpc("resources/read", {"uri": "agentic://memory/format"}, 7), home=home)
            assert "Memory File Format" in r_fmt["result"]["contents"][0]["text"]
            r_unk = handle_request(_rpc("resources/read", {"uri": "agentic://unknown"}, 8), home=home)
            assert r_unk["error"]["code"] == -32602

            # Remaining Core memory CRUD tools
            eid = data_w["id"]
            r_rd = handle_request(_rpc("tools/call", {"name": "memory_read", "arguments": {"id": eid}}, 9), home=home)
            assert json.loads(r_rd["result"]["content"][0]["text"])["id"] == eid
            r_up = handle_request(_rpc("tools/call", {"name": "memory_update", "arguments": {"id": eid, "title": "Atomic writes v2"}}, 10), home=home)
            assert r_up["result"]["isError"] is False
            r_fb = handle_request(_rpc("tools/call", {"name": "memory_feedback", "arguments": {"id": eid, "helpful": True}}, 11), home=home)
            assert json.loads(r_fb["result"]["content"][0]["text"])["helpful"] is True
            r_ls = handle_request(_rpc("tools/call", {"name": "memory_list", "arguments": {}}, 12), home=home)
            assert json.loads(r_ls["result"]["content"][0]["text"])[0]["title"] == "Atomic writes v2"
            r_ls_neg = handle_request(_rpc("tools/call", {"name": "memory_list", "arguments": {"limit": -1}}, 120), home=home)
            assert json.loads(r_ls_neg["result"]["content"][0]["text"]) == []
            r_co = handle_request(_rpc("tools/call", {"name": "memory_consolidate", "arguments": {}}, 13), home=home)
            assert r_co["result"]["isError"] is False
            r_fg = handle_request(_rpc("tools/call", {"name": "memory_forget", "arguments": {"id": eid}}, 14), home=home)
            assert json.loads(r_fg["result"]["content"][0]["text"])["forgotten"] is True

            # Mocked skill_search & repo_tree handlers
            from unittest import mock

            set_installed_extensions(home, ["mcp-bridge", "repos", "skills-hub"])
            r_sk = handle_request(_rpc("tools/call", {"name": "skill_search", "arguments": {"query": "demo"}}, 15), home=home)
            assert r_sk["result"]["isError"] is False and json.loads(r_sk["result"]["content"][0]["text"]) == []
            with mock.patch("agentic.repo_inspect.repo_tree", return_value={"entries": [{"path": "README.md"}]}):
                r_tr = handle_request(_rpc("tools/call", {"name": "repo_tree", "arguments": {"repo": "o/r"}}, 16), home=home)
            assert json.loads(r_tr["result"]["content"][0]["text"])["entries"][0]["path"] == "README.md"
        finally:
            if old is None:
                os.environ.pop("APPFORGE_MEMORY_DIR", None)
            else:
                os.environ["APPFORGE_MEMORY_DIR"] = old


def test_vscode_mcp_json_lifecycle() -> None:
    parsed = _parse_jsonc('{\n  // comment\n  "servers": { "foo": { "url": "https://x.test/a//b", }, },\n  /* block */\n}\n')
    assert parsed["servers"]["foo"]["url"] == "https://x.test/a//b"

    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        if os.name == "nt":
            code_dir = home / "AppData" / "Roaming" / "Code" / "User"
        elif sys.platform == "darwin":
            code_dir = home / "Library" / "Application Support" / "Code" / "User"
        else:
            code_dir = home / ".config" / "Code" / "User"
        code_dir.mkdir(parents=True)
        mcp_json = code_dir / "mcp.json"
        mcp_json.write_text('{\n  // user comment\n  "servers": {\n    "existing": { "type": "stdio", "command": "echo", },\n  },\n}\n', encoding="utf-8")

        files = _vscode_mcp_files(home)
        assert mcp_json in files

        res_add = set_tool_state("agentic-mcp", True, home, agent="vscode")
        assert res_add["changed"] == ["vscode"]
        backup = mcp_json.with_name("mcp.json.agentic-backup")
        assert backup.is_file()
        doc = json.loads(mcp_json.read_text(encoding="utf-8"))
        assert doc["servers"]["agentic-mcp"]["type"] == "stdio"
        assert "existing" in doc["servers"]
        tools = {t["name"]: t for t in list_tools(home)}
        assert "vscode" in tools["agentic-mcp"]["enabled_in"]

        # Remove while 'existing' remains -> file stays
        res_rm = set_tool_state("agentic-mcp", False, home, agent="vscode")
        assert res_rm["changed"] == ["vscode"]
        assert mcp_json.is_file()
        assert "agentic-mcp" not in json.loads(mcp_json.read_text(encoding="utf-8"))["servers"]

        # Fresh empty file lifecycle -> drop_if_empty removes both mcp.json and backup
        mcp_json.unlink()
        backup.unlink()
        set_tool_state("agentic-mcp", True, home, agent="vscode")
        assert mcp_json.is_file()
        set_tool_state("agentic-mcp", False, home, agent="vscode")
        assert not mcp_json.exists() and not backup.exists()


def test_ext_install_remove_mcp_bridge_wires_vscode() -> None:
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        if os.name == "nt":
            code_dir = home / "AppData" / "Roaming" / "Code" / "User"
        elif sys.platform == "darwin":
            code_dir = home / "Library" / "Application Support" / "Code" / "User"
        else:
            code_dir = home / ".config" / "Code" / "User"
        code_dir.mkdir(parents=True)
        mcp_json = code_dir / "mcp.json"

        installed = install_extensions(["mcp-bridge"], home, run_network=False)
        assert "mcp-bridge" in installed
        doc = json.loads(mcp_json.read_text(encoding="utf-8"))
        assert "agentic-mcp" in doc["servers"]

        remaining = remove_extensions(["mcp-bridge"], home, run_system=False)
        assert "mcp-bridge" not in remaining
        assert not mcp_json.exists()


def test_browser_mcp_cli_argv_contract() -> None:
    import io
    from unittest import mock

    from agentic.mcp_server import _read_message

    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        set_installed_extensions(home, ["mcp-bridge", "stealth-browser"])
        cli_js = home / ".local" / "share" / "agentic-context" / "extensions" / "stealth-browser" / "cli.mjs"
        cli_js.parent.mkdir(parents=True)
        cli_js.write_text("// stub\n", encoding="utf-8")

        calls: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            del kwargs
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout='{"ok":true}', stderr="")

        with mock.patch("agentic.mcp_server.shutil.which", return_value="/usr/bin/node"), mock.patch(
            "agentic.mcp_server.subprocess.run", side_effect=fake_run
        ):
            r_snap = handle_request(
                _rpc("tools/call", {"name": "browser_snapshot", "arguments": {"tab": "t1"}}, 1), home=home
            )
            r_nav = handle_request(
                _rpc("tools/call", {"name": "browser_navigate", "arguments": {"tab": "t1", "url": "https://example.com"}}, 2),
                home=home,
            )
            r_act = handle_request(
                _rpc("tools/call", {"name": "browser_act", "arguments": {"tab": "t1", "action": "click", "ref": "e3", "value": "hi"}}, 3),
                home=home,
            )
            r_miss = handle_request(
                _rpc("tools/call", {"name": "browser_navigate", "arguments": {"url": "https://example.com"}}, 4),
                home=home,
            )

        assert r_snap["result"]["isError"] is False
        assert r_nav["result"]["isError"] is False
        assert r_act["result"]["isError"] is False
        assert r_miss["result"]["isError"] is True
        assert calls[0][2:] == ["snapshot", "t1"]
        assert calls[1][2:] == ["navigate", "t1", "https://example.com"]
        assert calls[2][2] == "act" and calls[2][3] == "t1"
        assert json.loads(calls[2][4]) == {"action": "click", "ref": "e3", "value": "hi"}

        # Negative case: negative Content-Length is rejected
        bad_stream = io.BytesIO(b"Content-Length: -5\r\n\r\n")
        try:
            _read_message(bad_stream)
            raise AssertionError("expected ValueError for negative Content-Length")
        except ValueError:
            pass


def main() -> None:
    test_stdio_subprocess_roundtrip()
    test_dynamic_extension_tool_gating()
    test_memory_tools_and_resources()
    test_vscode_mcp_json_lifecycle()
    test_ext_install_remove_mcp_bridge_wires_vscode()
    test_browser_mcp_cli_argv_contract()
    print("OK: 6 Wave 7 mcp-bridge & VS Code mcp.json tests passed")


if __name__ == "__main__":
    main()
