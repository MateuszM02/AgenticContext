#!/usr/bin/env python3
"""Local non-LLM web researcher: keyless search (ddgs) + clean text extraction (trafilatura)."""
from __future__ import annotations

import argparse
import hashlib
import http.client
import ipaddress
import json
import socket
import ssl
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPHandler, HTTPRedirectHandler, HTTPSHandler, Request, build_opener

warnings.filterwarnings("ignore", message=".*SOCKS support.*")

__version__ = "1.0.0"
_REPO = Path(__file__).resolve().parent.parent
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))
from agentic.common import safe_home  # noqa: E402

CACHE_DIR = safe_home(fallback_cwd=True) / ".cache" / "agentic-context" / "web-research"  # type: ignore[operator]
CACHE_TTL_S = 3600
MAX_HTML_BYTES = 5 * 1024 * 1024
DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _require_trafilatura():
    try:
        import trafilatura  # type: ignore

        return trafilatura
    except ImportError:
        sys.exit("web-research: missing 'trafilatura'. Run `python3 install.py` in AgenticContext.")


def _require_ddgs():
    try:
        from ddgs import DDGS  # type: ignore

        return DDGS
    except ImportError:
        try:
            from duckduckgo_search import DDGS  # type: ignore

            return DDGS
        except ImportError:
            sys.exit("web-research: missing 'ddgs'. Run `python3 install.py` in AgenticContext.")


def _cache_path(key: str) -> Path:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    return CACHE_DIR / f"{digest}.json"


def _cache_get(key: str) -> dict | None:
    p = _cache_path(key)
    if not p.is_file():
        return None
    try:
        if time.time() - p.stat().st_mtime > CACHE_TTL_S:
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _cache_put(key: str, data: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _cache_path(key).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _extract_html(html: str, url: str, fmt: str, max_chars: int, trafilatura) -> dict:
    meta_out = trafilatura.extract(
        html,
        url=url or None,
        include_comments=False,
        include_tables=True,
        include_links=(fmt == "markdown"),
        favor_precision=False,
        output_format="json",
        with_metadata=True,
    )
    meta: dict = {}
    if meta_out:
        try:
            meta = json.loads(meta_out)
        except ValueError:
            meta = {}

    if fmt in ("json", "text"):
        text = str(meta.get("text") or meta.get("raw_text") or "").strip()
    else:
        text = str(
            trafilatura.extract(
                html,
                url=url or None,
                include_comments=False,
                include_tables=True,
                include_links=True,
                output_format="markdown",
            )
            or meta.get("text")
            or ""
        ).strip()

    truncated = False
    if max_chars > 0 and len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n...[truncated]"
        truncated = True

    host = meta.get("hostname") or (urlparse(url).hostname if url else "") or ""
    return {
        "url": url,
        "title": str(meta.get("title") or "").strip(),
        "author": str(meta.get("author") or "").strip(),
        "date": str(meta.get("date") or "").strip(),
        "hostname": str(host),
        "text": text,
        "chars": len(text),
        "truncated": truncated,
    }


_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata.goog"})
_SIX_TO_FOUR_NET = ipaddress.ip_network("2002::/16")


def _is_disallowed_ip(addr: str) -> bool:
    raw = (addr or "").strip().strip("[]")
    if "%" in raw:
        raw = raw.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _SIX_TO_FOUR_NET:
            return True
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NET:
        return True
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified


def _resolve_public_ip(url: str) -> tuple[str | None, str | None]:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return None, "missing hostname"
    if host in _BLOCKED_METADATA_HOSTS:
        return None, f"refusing cloud metadata host {host!r} (pass --allow-private to override)"
    try:
        ip_literal = host.strip("[]")
        ipaddress.ip_address(ip_literal.split("%", 1)[0])
        if _is_disallowed_ip(ip_literal):
            return None, f"refusing private/loopback/link-local address {ip_literal} for {host!r} (pass --allow-private to override)"
        return ip_literal.split("%", 1)[0], None
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        return None, f"could not resolve host {host!r}: {e}"
    if not infos:
        return None, f"could not resolve host {host!r}"
    for info in infos:
        ip_str = info[4][0]
        if _is_disallowed_ip(ip_str):
            return None, f"refusing private/loopback/link-local address {ip_str} for {host!r} (pass --allow-private to override)"
    return infos[0][4][0], None


def _default_check_public_host(url: str) -> str | None:
    _, err = _resolve_public_ip(url)
    return err


_check_public_host = _default_check_public_host


def _pinned_opener(pinned_ip: str, orig_host: str):
    class _PinnedHTTPConn(http.client.HTTPConnection):
        def connect(self) -> None:
            self.sock = socket.create_connection((pinned_ip, self.port), self.timeout, self.source_address)
            if self._tunnel_host:
                self._tunnel()

    class _PinnedHTTPSConn(http.client.HTTPSConnection):
        def connect(self) -> None:
            raw_sock = socket.create_connection((pinned_ip, self.port), self.timeout, self.source_address)
            if self._tunnel_host:
                self.sock = raw_sock
                self._tunnel()
            ctx = self._context if self._context is not None else ssl.create_default_context()
            self.sock = ctx.wrap_socket(raw_sock, server_hostname=orig_host)

    class _PinnedHTTPHandler(HTTPHandler):
        def http_open(self, req):
            return self.do_open(_PinnedHTTPConn, req)

    class _PinnedHTTPSHandler(HTTPSHandler):
        def https_open(self, req):
            return self.do_open(_PinnedHTTPSConn, req)

    return build_opener(_NoRedirectHandler(), _PinnedHTTPHandler(), _PinnedHTTPSHandler())


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch_html_safe(url: str, timeout: int, allow_private: bool = False, max_redirects: int = 5) -> tuple[str | None, str | None]:
    """Fetches HTML while validating scheme and pinning resolved IPs on every redirect hop."""
    current = url
    for _ in range(max_redirects + 1):
        parsed = urlparse(current)
        if parsed.scheme not in ("http", "https"):
            return None, f"unsupported URL scheme: {parsed.scheme!r}"
        if allow_private:
            opener = build_opener(_NoRedirectHandler())
        elif _check_public_host is not _default_check_public_host:
            err = _check_public_host(current)
            if err:
                return None, err
            opener = build_opener(_NoRedirectHandler())
        else:
            pinned_ip, err = _resolve_public_ip(current)
            if err or not pinned_ip:
                return None, err or "could not resolve host"
            opener = _pinned_opener(pinned_ip, (parsed.hostname or "").strip("[]"))
        req = Request(current, headers={"User-Agent": DEFAULT_UA})
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(MAX_HTML_BYTES + 1)
                if len(raw) > MAX_HTML_BYTES:
                    return None, f"response exceeds {MAX_HTML_BYTES} byte limit"
                charset = resp.headers.get_content_charset() or "utf-8"
                try:
                    return raw.decode(charset, errors="replace"), None
                except LookupError:
                    return raw.decode("utf-8", errors="replace"), None
        except HTTPError as exc:
            if exc.code in (301, 302, 303, 307, 308):
                loc = (exc.headers.get("Location") if exc.headers else None) or ""
                loc = loc.strip()
                exc.close()
                if not loc:
                    return None, f"redirect HTTP {exc.code} missing Location header"
                current = urljoin(current, loc)
                continue
            code = exc.code
            exc.close()
            return None, f"HTTP {code} while fetching {current}"
        except (URLError, OSError) as exc:
            return None, f"failed to download page ({exc})"
    return None, f"too many redirects (>{max_redirects})"


def _fetch_one(url: str, fmt: str, max_chars: int, timeout: int, use_cache: bool, trafilatura, allow_private: bool = False) -> dict:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return {"url": url, "error": f"unsupported URL scheme: {parsed.scheme!r}"}
    if not allow_private:
        err = _check_public_host(url)
        if err:
            return {"url": url, "error": err}
    key = f"{url}|{fmt}|{max_chars}"
    if use_cache:
        cached = _cache_get(key)
        if cached:
            return cached
    if allow_private:
        try:
            from trafilatura.settings import use_config  # type: ignore

            cfg = use_config()
            cfg.set("DEFAULT", "DOWNLOAD_TIMEOUT", str(timeout))
            cfg.set("DEFAULT", "USER_AGENTS", DEFAULT_UA)
            cfg.set("DEFAULT", "MAX_FILE_SIZE", str(MAX_HTML_BYTES))
            html = trafilatura.fetch_url(url, config=cfg)
        except Exception:
            html = trafilatura.fetch_url(url)
        fetch_err = None if html else "failed to download page (blocked, timeout, or empty response)"
    else:
        html, fetch_err = _fetch_html_safe(url, timeout, allow_private=False)
    if fetch_err or not html:
        return {"url": url, "error": fetch_err or "failed to download page (blocked, timeout, or empty response)"}
    if len(html.encode("utf-8", errors="replace")) > MAX_HTML_BYTES:
        return {"url": url, "error": f"response exceeds {MAX_HTML_BYTES} byte limit"}
    rec = _extract_html(html, url, fmt, max_chars, trafilatura)
    if use_cache and rec.get("text"):
        _cache_put(key, rec)
    return rec


def cmd_search(args: argparse.Namespace) -> int:
    ddgs_cls = _require_ddgs()
    results: list[dict] = []
    with ddgs_cls() as ddgs:
        kwargs: dict = {"max_results": args.max}
        if args.region and args.region != "wt-wt":
            kwargs["region"] = args.region
        for row in ddgs.text(args.query, **kwargs):
            results.append({
                "title": str(row.get("title") or "").strip(),
                "url": str(row.get("href") or row.get("url") or "").strip(),
                "snippet": str(row.get("body") or row.get("snippet") or "").strip(),
            })
    if args.json:
        print(json.dumps({"query": args.query, "results": results}, ensure_ascii=False, indent=2))
        return 0
    if not results:
        print("No results found.")
        return 0
    for i, r in enumerate(results, 1):
        print(f"{i}. {r['title']}\n   {r['url']}")
        if r["snippet"]:
            print(f"   {r['snippet']}")
    return 0


def _print_fetch_text(rec: dict) -> None:
    if rec.get("error"):
        print(f"=== {rec['url']} ===\nERROR: {rec['error']}\n")
        return
    hdr = f"=== {rec.get('title') or rec.get('url') or 'document'} ==="
    meta_parts = [p for p in (rec.get("url"), rec.get("author"), rec.get("date")) if p]
    print(hdr)
    if meta_parts:
        print(" | ".join(meta_parts))
    print()
    print(rec.get("text") or "(no main text extracted)")
    print()


def cmd_fetch(args: argparse.Namespace) -> int:
    trafilatura = _require_trafilatura()
    records: list[dict] = []
    if args.html_file:
        p = Path(args.html_file)
        if not p.is_file():
            sys.exit(f"web-research: file not found: {p}")
        if p.stat().st_size > MAX_HTML_BYTES:
            sys.exit(f"web-research: HTML file exceeds {MAX_HTML_BYTES} byte limit")
        html = p.read_text(encoding="utf-8", errors="replace")
        url = args.urls[0] if args.urls else f"file://{p.resolve().as_posix()}"
        records.append(_extract_html(html, url, args.format, args.max_chars, trafilatura))
    elif args.stdin:
        raw = sys.stdin.buffer.read(MAX_HTML_BYTES + 1)
        if len(raw) > MAX_HTML_BYTES:
            sys.exit(f"web-research: stdin HTML exceeds {MAX_HTML_BYTES} byte limit")
        html = raw.decode("utf-8", errors="replace")
        url = args.urls[0] if args.urls else ""
        records.append(_extract_html(html, url, args.format, args.max_chars, trafilatura))
    else:
        if not args.urls:
            sys.exit("web-research fetch: provide one or more URLs, --html-file, or --stdin")
        ordered: dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=min(4, len(args.urls))) as pool:
            futs = {
                pool.submit(
                    _fetch_one,
                    u,
                    args.format,
                    args.max_chars,
                    args.timeout,
                    not args.no_cache,
                    trafilatura,
                    args.allow_private,
                ): u
                for u in args.urls
            }
            for fut in as_completed(futs):
                u = futs[fut]
                ordered[u] = fut.result()
        records = [ordered[u] for u in args.urls]

    if args.format == "json":
        print(json.dumps(records if len(records) > 1 else records[0], ensure_ascii=False, indent=2))
    else:
        for rec in records:
            _print_fetch_text(rec)
    return 1 if all(r.get("error") for r in records) else 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="web-research",
        description="Keyless web search + non-LLM HTML-to-clean-text extraction (ddgs + trafilatura).",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp_s = sub.add_parser("search", help="Search the web without API keys (DuckDuckGo via ddgs).")
    sp_s.add_argument("query", help="Search query string.")
    sp_s.add_argument("--max", type=int, default=5, help="Max results (default: 5).")
    sp_s.add_argument("--region", default="us-en", help="Region code (default: us-en; pass wt-wt to omit).")
    sp_s.add_argument("--json", action="store_true", help="Emit JSON output.")
    sp_s.set_defaults(func=cmd_search)

    sp_f = sub.add_parser("fetch", help="Extract clean readable text/markdown from URLs or HTML (no LLM).")
    sp_f.add_argument("urls", nargs="*", help="HTTP(S) URLs to fetch (or label URL with --html-file/--stdin).")
    sp_f.add_argument("--max-chars", type=int, default=8000, help="Per-page char cap (default: 8000; 0 = unlimited).")
    sp_f.add_argument("--format", choices=("text", "markdown", "json"), default="text", help="Output format.")
    sp_f.add_argument("--timeout", type=int, default=15, help="Per-URL timeout in seconds (default: 15).")
    sp_f.add_argument("--no-cache", action="store_true", help="Bypass 1-hour local extraction cache.")
    sp_f.add_argument("--allow-private", action="store_true", help="Allow fetching loopback/private/link-local IPs.")
    sp_f.add_argument("--html-file", help="Extract offline from a local HTML file.")
    sp_f.add_argument("--stdin", action="store_true", help="Extract offline from HTML on stdin.")
    sp_f.set_defaults(func=cmd_fetch)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
