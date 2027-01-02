"""Pure-Python stdlib JSON-RPC 2.0 stdio MCP server for AgenticContext."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from agentic import REPO
from agentic.extensions import get_installed_extensions
from agentic.extensions.sidecar import sidecar_install_dir
from agentic.installer.cli_meta import read_version
from agentic.memory import (
    DEFAULT_MAX_ENTRIES,
    DEFAULT_MAX_MB,
    KINDS,
    bm25_rank,
    compute_stats,
    consolidate_store,
    feedback_entry,
    forget_entry,
    load_entries,
    locate_id,
    public_item,
    resolve_default_memory_dir,
    update_entry,
    write_entry,
    write_format_md,
    write_index,
)

JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_INTERNAL_ERROR = -32603
PROTOCOL_VERSION = "2024-11-05"

ToolHandler = Callable[[dict[str, Any], Path], Any]


def _resolve_mem_store(home: Path) -> Path:
    return resolve_default_memory_dir(home=home, env=dict(os.environ))


def _obj_schema(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(required)
    return schema


def _run_stealth_browser(action: str, cli_args: list[str], home: Path) -> str:
    cli_js = sidecar_install_dir(home, "stealth-browser") / "cli.mjs"
    node = shutil.which("node")
    if not cli_js.is_file() or not node:
        raise RuntimeError("stealth-browser sidecar runtime is missing; run: agentic-context ext install stealth-browser")
    res = subprocess.run([node, str(cli_js), action, *cli_args], capture_output=True, text=True, check=False, timeout=120)
    if res.returncode != 0:
        raise RuntimeError((res.stderr or res.stdout or f"browser {action} failed ({res.returncode})").strip())
    return res.stdout.strip()


def _skill_catalog_path(home: Path) -> Path:
    return home.resolve() / ".cache" / "agentic-context" / "skills.db"


def _find_skill_item(catalog: Any, ident: str) -> dict[str, Any]:
    item = catalog.get(ident) or (catalog.by_name(ident)[0] if catalog.by_name(ident) else None)
    if not item:
        raise ValueError(f"skill item not found: {ident!r}")
    return item


def _core_tools() -> list[tuple[dict[str, Any], ToolHandler]]:
    def h_recall(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        items = load_entries(store, str(args.get("scope") or "all"), args.get("project"))
        limit = max(0, int(args["limit"]) if args.get("limit") is not None else 10)
        top = bm25_rank(items, str(args.get("query") or ""), limit=limit)
        if top:
            try:
                from agentic.memory.recall import record_recall_hits

                record_recall_hits(store, [i["id"] for i in top])
            except OSError:
                pass
        return [public_item(i) for i in top]

    def h_read(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        it = locate_id(store, str(args["id"]))
        try:
            from agentic.memory.recall import record_recall_hits

            record_recall_hits(store, [it["id"]])
        except OSError:
            pass
        return public_item(it)

    def h_write(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        entry_id, merged = write_entry(
            store,
            kind=str(args.get("kind") or "lesson"),
            raw_title=str(args["title"]),
            body=str(args.get("body") or ""),
            tags_raw=str(args.get("tags") or ""),
            scope=args.get("scope"),
            project=args.get("project"),
            pinned=bool(args.get("pinned", False)),
            force=bool(args.get("force", False)),
            cwd=Path.cwd(),
        )
        return {"id": entry_id, "merged": merged}

    def h_update(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        entry_id = update_entry(
            store,
            str(args["id"]),
            raw_title=args.get("title"),
            raw_body=args.get("body"),
            tags_raw=args.get("tags"),
            kind=args.get("kind"),
            pinned=args.get("pinned"),
        )
        return {"id": entry_id}

    def h_feedback(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        helpful = bool(args.get("helpful", True))
        return {"id": feedback_entry(store, str(args["id"]), helpful), "helpful": helpful}

    def h_forget(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        return {"id": forget_entry(store, str(args["id"])), "forgotten": True}

    def h_list(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        items = load_entries(store, str(args.get("scope") or "all"), args.get("project"))
        items.sort(key=lambda x: (-x["strength"], x["title"]))
        limit = max(0, int(args["limit"]) if args.get("limit") is not None else 50)
        return [public_item(i) for i in items[:limit]]

    def h_stats(args: dict[str, Any], home: Path) -> Any:
        del args
        return compute_stats(_resolve_mem_store(home))

    def h_consolidate(args: dict[str, Any], home: Path) -> Any:
        store = _resolve_mem_store(home)
        return consolidate_store(
            store,
            max_entries=int(args.get("max_entries") or DEFAULT_MAX_ENTRIES),
            max_mb=float(args.get("max_mb") or DEFAULT_MAX_MB),
        )

    return [
        ({"name": "memory_recall", "description": "Search shared long-term memory with BM25 and decay ranking.", "inputSchema": _obj_schema({"query": {"type": "string"}, "scope": {"type": "string", "enum": ["all", "global", "project"]}, "project": {"type": "string"}, "limit": {"type": "integer"}}, ("query",))}, h_recall),
        ({"name": "memory_read", "description": "Read a single memory entry by id.", "inputSchema": _obj_schema({"id": {"type": "string"}}, ("id",))}, h_read),
        ({"name": "memory_write", "description": "Write or deduplicate a memory entry (never store secrets).", "inputSchema": _obj_schema({"title": {"type": "string"}, "body": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}, "tags": {"type": "string"}, "scope": {"type": "string", "enum": ["global", "project"]}, "project": {"type": "string"}, "pinned": {"type": "boolean"}, "force": {"type": "boolean"}}, ("title",))}, h_write),
        ({"name": "memory_update", "description": "Update an existing memory entry by id.", "inputSchema": _obj_schema({"id": {"type": "string"}, "title": {"type": "string"}, "body": {"type": "string"}, "tags": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}, "pinned": {"type": "boolean"}}, ("id",))}, h_update),
        ({"name": "memory_feedback", "description": "Record helpful/wrong feedback on a memory entry.", "inputSchema": _obj_schema({"id": {"type": "string"}, "helpful": {"type": "boolean"}}, ("id", "helpful"))}, h_feedback),
        ({"name": "memory_forget", "description": "Delete a memory entry by id.", "inputSchema": _obj_schema({"id": {"type": "string"}}, ("id",))}, h_forget),
        ({"name": "memory_list", "description": "List active memory entries sorted by strength.", "inputSchema": _obj_schema({"scope": {"type": "string", "enum": ["all", "global", "project"]}, "project": {"type": "string"}, "limit": {"type": "integer"}})}, h_list),
        ({"name": "memory_stats", "description": "Return memory store entry counts, sizes, and limits.", "inputSchema": _obj_schema({})}, h_stats),
        ({"name": "memory_consolidate", "description": "Merge near-duplicate memories and enforce store limits.", "inputSchema": _obj_schema({"max_entries": {"type": "integer"}, "max_mb": {"type": "number"}})}, h_consolidate),
    ]


def _skills_tools() -> list[tuple[dict[str, Any], ToolHandler]]:
    def h_search(args: dict[str, Any], home: Path) -> Any:
        from agentic.skills_catalog import SkillCatalog

        cat = SkillCatalog(_skill_catalog_path(home))
        try:
            srcs = [str(args["source"])] if args.get("source") else None
            return cat.search(str(args.get("query") or ""), kind=args.get("kind"), sources=srcs, limit=int(args.get("limit") or 15))
        finally:
            cat.close()

    def h_get(args: dict[str, Any], home: Path) -> Any:
        from agentic.github_client import gh_raw
        from agentic.skills_catalog import SkillCatalog

        cat = SkillCatalog(_skill_catalog_path(home))
        try:
            item = _find_skill_item(cat, str(args["id"]))
            out = dict(item)
            loc = item.get("location")
            if item.get("kind") == "skill" and isinstance(loc, dict):
                prefix = f"{loc['path']}/" if loc.get("path") else ""
                out["content"] = gh_raw(loc["owner"], loc["repo"], loc["ref"], f"{prefix}SKILL.md")
            return out
        finally:
            cat.close()

    def h_install(args: dict[str, Any], home: Path) -> Any:
        from agentic.skills_catalog import SkillCatalog, install_skill_item

        cat = SkillCatalog(_skill_catalog_path(home))
        try:
            item = _find_skill_item(cat, str(args["id"]))
            scope = str(args.get("scope") or "user")
            return install_skill_item(
                item,
                client=str(args.get("client") or "claude"),
                scope=scope,
                home=home,
                project_dir=Path.cwd() if scope == "project" else None,
                overwrite=bool(args.get("overwrite", False)),
                accept_risks=bool(args.get("accept_risks", False)),
            )
        finally:
            cat.close()

    def h_lint(args: dict[str, Any], home: Path) -> Any:
        del home
        from agentic.skills_catalog import lint_skill_path

        return lint_skill_path(Path(str(args["path"])))

    def h_sync(args: dict[str, Any], home: Path) -> Any:
        from agentic.skills_catalog import SkillCatalog, load_sources_config, sync_source
        from agentic.skills_catalog.sync import sync_community_catalog

        cat = SkillCatalog(_skill_catalog_path(home))
        try:
            cfg = load_sources_config(home)
            force = bool(args.get("force", False))
            reports = [sync_source(cat, s, force=force) for s in cfg["sources"]]
            if cfg["community"]:
                reports.append(sync_community_catalog(cat))
            return reports
        finally:
            cat.close()

    def h_sources(args: dict[str, Any], home: Path) -> Any:
        del args
        from agentic.skills_catalog import load_sources_config

        return load_sources_config(home)

    return [
        ({"name": "skill_search", "description": "Search indexed agent skills and plugins (skills-hub ext).", "inputSchema": _obj_schema({"query": {"type": "string"}, "kind": {"type": "string"}, "source": {"type": "string"}, "limit": {"type": "integer"}})}, h_search),
        ({"name": "skill_get", "description": "Fetch full metadata and SKILL.md content for an indexed skill.", "inputSchema": _obj_schema({"id": {"type": "string"}}, ("id",))}, h_get),
        ({"name": "skill_install", "description": "Install a skill or plugin into a target agent with risk gate.", "inputSchema": _obj_schema({"id": {"type": "string"}, "client": {"type": "string"}, "scope": {"type": "string", "enum": ["user", "project"]}, "overwrite": {"type": "boolean"}, "accept_risks": {"type": "boolean"}}, ("id",))}, h_install),
        ({"name": "skill_lint", "description": "Lint a local SKILL.md directory or file for quality and risks.", "inputSchema": _obj_schema({"path": {"type": "string"}}, ("path",))}, h_lint),
        ({"name": "skills_sync", "description": "Sync configured skills-hub catalog sources.", "inputSchema": _obj_schema({"force": {"type": "boolean"}})}, h_sync),
        ({"name": "skill_sources", "description": "List configured skills-hub catalog sources.", "inputSchema": _obj_schema({})}, h_sources),
    ]


def _repos_tools() -> list[tuple[dict[str, Any], ToolHandler]]:
    def h_tree(args: dict[str, Any], home: Path) -> Any:
        del home
        from agentic.repo_inspect import repo_tree

        return repo_tree(
            str(args["repo"]),
            subpath=str(args.get("path") or ""),
            ref=str(args.get("ref") or "HEAD"),
            recursive=bool(args.get("recursive", False)),
            limit=int(args.get("limit") or 500),
        )

    def h_read(args: dict[str, Any], home: Path) -> Any:
        del home
        from agentic.repo_inspect import repo_read_file

        return repo_read_file(
            str(args["repo"]),
            str(args["file_path"]),
            ref=str(args.get("ref") or "HEAD"),
            offset=int(args.get("offset") or 0),
            max_chars=int(args.get("max_chars") or 40000),
        )

    return [
        ({"name": "repo_tree", "description": "List remote GitHub repository tree without cloning (repos ext).", "inputSchema": _obj_schema({"repo": {"type": "string"}, "path": {"type": "string"}, "ref": {"type": "string"}, "recursive": {"type": "boolean"}, "limit": {"type": "integer"}}, ("repo",))}, h_tree),
        ({"name": "repo_read_file", "description": "Read a file chunk from a remote GitHub repository without cloning.", "inputSchema": _obj_schema({"repo": {"type": "string"}, "file_path": {"type": "string"}, "ref": {"type": "string"}, "offset": {"type": "integer"}, "max_chars": {"type": "integer"}}, ("repo", "file_path"))}, h_read),
    ]


def _browser_tools() -> list[tuple[dict[str, Any], ToolHandler]]:
    def _wrap(action: str, keys: tuple[str, ...]) -> ToolHandler:
        def _handler(args: dict[str, Any], home: Path) -> Any:
            cli_args = [str(args[k]) for k in keys if args.get(k) is not None]
            return _run_stealth_browser(action, cli_args, home)

        return _handler

    def h_snapshot(args: dict[str, Any], home: Path) -> Any:
        return _run_stealth_browser("snapshot", [str(args["tab"])], home)

    def h_navigate(args: dict[str, Any], home: Path) -> Any:
        return _run_stealth_browser("navigate", [str(args["tab"]), str(args["url"])], home)

    def h_act(args: dict[str, Any], home: Path) -> Any:
        payload = {k: args[k] for k in ("action", "ref", "value") if args.get(k) is not None}
        return _run_stealth_browser("act", [str(args["tab"]), json.dumps(payload)], home)

    return [
        ({"name": "browser_open", "description": "Open a URL in stealth Camoufox browser (stealth-browser ext).", "inputSchema": _obj_schema({"url": {"type": "string"}}, ("url",))}, _wrap("open", ("url",))),
        ({"name": "browser_snapshot", "description": "Capture accessibility snapshot of a stealth browser tab.", "inputSchema": _obj_schema({"tab": {"type": "string"}}, ("tab",))}, h_snapshot),
        ({"name": "browser_act", "description": "Perform an action on an element ref in a stealth browser tab.", "inputSchema": _obj_schema({"tab": {"type": "string"}, "action": {"type": "string"}, "ref": {"type": "string"}, "value": {"type": "string"}}, ("tab", "action"))}, h_act),
        ({"name": "browser_navigate", "description": "Navigate a stealth browser tab to a URL or macro.", "inputSchema": _obj_schema({"tab": {"type": "string"}, "url": {"type": "string"}}, ("tab", "url"))}, h_navigate),
        ({"name": "browser_tabs", "description": "List open stealth browser tabs.", "inputSchema": _obj_schema({})}, _wrap("tabs", ())),
    ]


def build_tool_registry(home: Path, *, allow_all: bool = False) -> tuple[list[dict[str, Any]], dict[str, ToolHandler]]:
    """Builds MCP tool definitions and handlers gated by installed extensions."""
    installed = set(get_installed_extensions(home))
    entries = list(_core_tools())
    if allow_all or "skills-hub" in installed:
        entries.extend(_skills_tools())
    if allow_all or "repos" in installed:
        entries.extend(_repos_tools())
    if allow_all or "stealth-browser" in installed:
        entries.extend(_browser_tools())
    defs = [d for d, _ in entries]
    handlers = {d["name"]: fn for d, fn in entries}
    return defs, handlers


def _ok(msg_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _err(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _read_memory_resource(uri: str, home: Path) -> dict[str, Any]:
    store = _resolve_mem_store(home)
    if uri == "agentic://memory/index":
        index_path = store / "INDEX.md"
        if not index_path.is_file():
            write_index(store)
        text = index_path.read_text(encoding="utf-8", errors="replace")
        return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
    if uri == "agentic://memory/format":
        fmt_path = write_format_md(store)
        text = fmt_path.read_text(encoding="utf-8", errors="replace")
        return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
    raise KeyError(uri)


def _handle_tools_call(msg_id: Any, params: dict[str, Any], home: Path, allow_all: bool) -> dict[str, Any]:
    name = params.get("name")
    arguments = params.get("arguments")
    if not isinstance(name, str) or (arguments is not None and not isinstance(arguments, dict)):
        return _err(msg_id, JSONRPC_INVALID_PARAMS, "tools/call requires string 'name' and optional object 'arguments'")
    _, handlers = build_tool_registry(home, allow_all=allow_all)
    handler = handlers.get(name)
    if handler is None:
        return _err(msg_id, JSONRPC_INVALID_PARAMS, f"Unknown or disabled tool: {name!r}")
    try:
        res = handler(arguments or {}, home)
        text = res if isinstance(res, str) else json.dumps(res, indent=2, ensure_ascii=False)
        return _ok(msg_id, {"content": [{"type": "text", "text": text}], "isError": False})
    except (SystemExit, ValueError, RuntimeError, OSError, KeyError, TypeError, sqlite3.Error) as exc:
        return _ok(msg_id, {"content": [{"type": "text", "text": str(exc)}], "isError": True})


def _handle_resources_read(msg_id: Any, params: dict[str, Any], home: Path) -> dict[str, Any]:
    uri = params.get("uri")
    if not isinstance(uri, str):
        return _err(msg_id, JSONRPC_INVALID_PARAMS, "resources/read requires string 'uri'")
    try:
        return _ok(msg_id, _read_memory_resource(uri, home))
    except KeyError:
        return _err(msg_id, JSONRPC_INVALID_PARAMS, f"Unknown resource URI: {uri!r}")
    except OSError as exc:
        return _err(msg_id, JSONRPC_INTERNAL_ERROR, str(exc))


def handle_request(msg: dict[str, Any], *, home: Path, allow_all: bool = False) -> dict[str, Any] | None:
    """Processes one JSON-RPC 2.0 request/notification dict and returns response dict or None."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _err(msg.get("id") if isinstance(msg, dict) else None, JSONRPC_INVALID_REQUEST, "Invalid Request")
    method = str(msg["method"])
    msg_id = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}

    if msg_id is None or method.startswith("notifications/"):
        return None
    if method == "initialize":
        req_ver = params.get("protocolVersion")
        ver = str(req_ver) if isinstance(req_ver, str) and req_ver else PROTOCOL_VERSION
        return _ok(msg_id, {
            "protocolVersion": ver,
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "agentic-context", "version": read_version(REPO)},
        })
    if method == "ping":
        return _ok(msg_id, {})
    if method == "tools/list":
        defs, _ = build_tool_registry(home, allow_all=allow_all)
        return _ok(msg_id, {"tools": defs})
    if method == "tools/call":
        return _handle_tools_call(msg_id, params, home, allow_all)
    if method == "resources/list":
        return _ok(msg_id, {
            "resources": [
                {"uri": "agentic://memory/index", "name": "Memory INDEX.md", "mimeType": "text/markdown"},
                {"uri": "agentic://memory/format", "name": "Memory FORMAT.md", "mimeType": "text/markdown"},
            ]
        })
    if method == "resources/read":
        return _handle_resources_read(msg_id, params, home)
    return _err(msg_id, JSONRPC_METHOD_NOT_FOUND, f"Method not found: {method!r}")


class _FramedParseError(ValueError):
    def __init__(self, exc: Exception, framed: bool) -> None:
        super().__init__(str(exc))
        self.framed = framed


def _read_message(stream: Any) -> tuple[dict[str, Any] | None, bool]:
    """Reads either Content-Length framed or newline-delimited JSON-RPC message. Returns (msg, framed)."""
    while True:
        raw_line = stream.readline()
        if not raw_line:
            return None, False
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.lower().startswith("content-length:"):
            try:
                length = int(line.split(":", 1)[1].strip())
                if length < 0 or length > 32 * 1024 * 1024:
                    raise ValueError(f"invalid Content-Length: {length}")
                while True:
                    hdr = stream.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                body = stream.read(length)
                return json.loads(body.decode("utf-8")), True
            except (ValueError, json.JSONDecodeError) as exc:
                raise _FramedParseError(exc, framed=True) from exc
        try:
            return json.loads(line), False
        except (ValueError, json.JSONDecodeError) as exc:
            raise _FramedParseError(exc, framed=False) from exc


def _write_message(stream: Any, payload: dict[str, Any], *, framed: bool) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if framed:
        stream.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii") + encoded)
    else:
        stream.write(encoded + b"\n")
    stream.flush()


def serve_stdio(*, home: Path, allow_all: bool = False) -> int:
    """Runs the stdio JSON-RPC 2.0 MCP loop until EOF. Never writes logs to stdout."""
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        try:
            msg, framed = _read_message(stdin)
        except (ValueError, json.JSONDecodeError) as exc:
            framed_err = bool(getattr(exc, "framed", False))
            sys.stderr.write(f"agentic-mcp parse error: {exc}\n")
            _write_message(stdout, _err(None, JSONRPC_PARSE_ERROR, f"Parse error: {exc}"), framed=framed_err)
            continue
        if msg is None:
            return 0
        resp = handle_request(msg, home=home, allow_all=allow_all)
        if resp is not None:
            _write_message(stdout, resp, framed=framed)
