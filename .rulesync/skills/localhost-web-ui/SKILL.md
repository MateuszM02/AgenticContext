---
name: localhost-web-ui
description: "Security and persistence checklist for 127.0.0.1 web dashboards: Host/Origin CSRF checks, atomic saves, write-only secrets."
---
# Localhost Web UI Checklist

Use when building or auditing local configuration/dashboard servers (FastAPI, Starlette, stdlib `http.server`).

## Rules
1. **Loopback bind only**: default to `127.0.0.1` (never `0.0.0.0` unless explicitly requested and authenticated).
2. **DNS-rebinding & CSRF protection**:
   - Validate the `Host` header against `{"127.0.0.1:<port>", "localhost:<port>", "[::1]:<port>"}`.
   - On mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`), require matching `Origin` (or `Referer`) from the same loopback host/port and/or a per-session CSRF token header.
3. **Atomic config persistence**: validate payloads before writing; persist via temp file + `os.replace`; return HTTP `400` on validation errors without corrupting the existing config file.
4. **Write-only secrets**: never return stored API keys/tokens in `GET` responses or HTML templates; expose booleans (`has_token: true`) or masked suffixes only, and leave existing secrets untouched when an empty placeholder is submitted.
5. **Path traversal & uploads**: canonicalize (`resolve()`) any requested/uploaded filename and verify the target root is in `target.parents`.
6. **Verification**: add offline test cases covering bad `Host`, cross-origin `POST`, invalid payload rollback, secret redaction, and `../` path traversal.
