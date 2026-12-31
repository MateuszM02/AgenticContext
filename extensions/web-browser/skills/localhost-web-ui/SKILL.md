---
name: localhost-web-ui
description: "Expert security & persistence recipes for 127.0.0.1 dashboards: Host DNS-rebinding check, Origin CSRF, security headers, atomic saves, write-only secrets."
---
# Localhost Web UI Security & Persistence

Use when building or auditing local dashboards/config servers (`FastAPI`, `Starlette`, `http.server`). Pair with `frontend-design` for visual/UX craft and `web-ui-verifier` for live testing.

## 1. Loopback Bind + DNS-Rebinding (`Host`) + CSRF (`Origin`)
A malicious website opened in the same browser can hit `http://127.0.0.1:<port>` via DNS rebinding (forged `Host`) or cross-origin form/fetch `POST`s. Guard **every** request:

```python
from urllib.parse import urlparse

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

def allowed_hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

def is_same_origin(origin_or_ref: str, port: int) -> bool:
    if not origin_or_ref:
        return False
    u = urlparse(origin_or_ref)
    return u.scheme == "http" and u.netloc in allowed_hosts(port)

def check_local_request(method: str, headers: dict[str, str], port: int) -> tuple[bool, str]:
    host = headers.get("host", "").lower()
    if host not in allowed_hosts(port):
        return False, "invalid Host header"
    if method.upper() in MUTATING:
        sfs = headers.get("sec-fetch-site", "").lower()
        if sfs and sfs not in ("same-origin", "none"):
            return False, "cross-site request blocked"
        origin = headers.get("origin") or headers.get("referer") or ""
        if origin and not is_same_origin(origin, port):
            return False, "cross-origin mutation blocked"
        if not origin and not headers.get("x-csrf-token"):
            return False, "missing Origin or CSRF token"
    return True, ""
```

- Bind strictly to `127.0.0.1` (never `0.0.0.0` unless explicitly requested and authenticated).
- Add defensive headers on all HTML/API responses: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cache-Control: no-store` on config/secret views, and a tight `Content-Security-Policy: default-src 'self'`.

## 2. Atomic Config Save With `400` Rollback
Validate **all** fields before touching disk; write to a temp file in the **same directory** (avoid cross-filesystem `EXDEV`), flush, then `os.replace`. On invalid input return HTTP `400` with field-level errors while keeping the existing file untouched.

## 3. Write-Only Secrets Sentinel Pattern
```python
# GET /api/config — NEVER echo the secret value (not even in HTML <input value=...>)
def redact_config(cfg: dict) -> dict:
    return {
        "max_items": cfg["max_items"],
        "api_token_set": bool(cfg.get("api_token")),
        # Optional: "api_token": "" (never masked middle chars if short)
    }

# POST /api/config — blank or omitted secret keeps existing stored value
def merge_secret(existing: str, incoming: str | None, clear: bool = False) -> str:
    if clear:
        return ""
    return incoming if (incoming is not None and incoming.strip()) else existing
```

## 4. Path Traversal & Upload Guard
```python
def safe_child(root: Path, user_name: str) -> Path:
    base = root.resolve()
    target = (base / user_name).resolve()
    if base not in target.parents:
        raise ValueError(f"path escapes root: {user_name!r}")
    return target
```

Also enforce maximum request body / upload size before reading into memory.

## 5. Required Offline Security Tests
Verify with `pytest` (`TestClient`) or `hurl`:
1. `GET /api/config` with `Host: evil.example` -> `403`.
2. `POST /api/config` with `Origin: https://evil.example` -> `403`.
3. `POST /api/config` with `Sec-Fetch-Site: cross-site` -> `403`.
4. `POST /api/config` with invalid value (`max_items: -1`) -> `400`, prior config bytes unchanged.
5. `GET /api/config` and `GET /` HTML contain zero literal secret token; `POST` with empty token preserves stored secret.
6. Upload/download filename `../../etc/passwd` -> `400`/`403`.
