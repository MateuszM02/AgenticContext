# Edge-Case Attack Matrix & Verification Recipes

Run through every row relevant to the code under test before finishing your test suite.

## 1. Numeric, Pagination & Off-by-One Boundaries

| Input / Scenario | Cases to Test | Typical Bug Caught |
| --- | --- | --- |
| Integers & counts | `0`, `1`, `-1`, `limit - 1`, `limit`, `limit + 1`, `sys.maxsize` / `MAX_SAFE_INTEGER` | `<` vs `<=`, empty page, overflow |
| Floats & currency | `0.0`, `-0.0`, `0.1 + 0.2`, `NaN`, `Inf`, `-Inf`, rounding half-even vs half-up | silent `NaN` propagation, penny drift |
| Pagination / slicing | `total == 0`, `total < page_size`, `total == page_size`, `total == page_size + 1`, page past end, negative offset | dropped last item, duplicate row, 500 on page 99 |
| Ratios & scores | denominator `0`, all identical items, 1-item corpus (tiny IDF/variance), extreme outliers | `ZeroDivisionError`, NaN sort order, broken threshold |

## 2. Strings, Unicode, Encoding & Cross-OS Paths

| Input / Scenario | Cases to Test | Typical Bug Caught |
| --- | --- | --- |
| Emptiness & whitespace | `""`, `" "`, `"\t\n"`, leading/trailing spaces, multiple internal spaces | crash on `lines[0]`, missed trim |
| Unicode & locales | Polish (`ą ć ę ł ń ó ś ź ż`), German (`ß`, +35% length), CJK, emoji/surrogates, combining accents (NFC vs NFD), RTL, ZWNJ (`U+200C`) | mangled regex, broken truncation, stripped ZWNJ, decimal comma (`1,5` vs `1.5`) |
| Line endings & BOM | UTF-8 BOM (`\xef\xbb\xbf`), CRLF (`\r\n`), LF (`\n`), missing trailing newline | `json.loads` crash, broken `#!` shebang, PowerShell piping `\ufeff` |
| Filesystem paths | spaces (`My App/file.py`), quotes/apostrophes (`O'Brien`), non-ASCII, relative vs absolute, symlink pointing outside root, macOS case-preserving vs Linux case-sensitive | unquoted shell split, ZipSlip, case-mismatch bypass |

## 3. Collections, Schemas & Malformed Inputs

- Empty (`[]`, `{}`), single element (boundary for sorting/dedup/joins), duplicate keys or duplicate entries.
- Wrong JSON types (`null` where list/dict expected, string `"123"` vs int `123`, top-level array `[]` where object expected).
- Missing optional keys, missing required keys, unknown extra keys (forward compatibility).
- Truncated/corrupt JSON, TOML with unescaped Windows backslashes, oversized payload (cap enforcement without OOM).
- Nested order/stability: deterministic tie-breaking when two items have equal score/timestamp.

## 4. State, Time, Persistence & Concurrency

- **Atomic writes & recovery**: verify partial write failure leaves previous file intact; verify temp files cleaned up.
- **SQLite / WAL / sync**: empty DB (v0 -> latest migration), corrupt DB quarantine & rebuild, `*.conflict*` files opened read-only (`?mode=ro`), `busy_timeout` lock contention, stale derived cache invalidated after source write.
- **Time & TTL**: exact boundary (`now - last == ttl - 1`, `ttl`, `ttl + 1`), clock skew (future timestamp), UTC vs local timezone, DST transition, leap day (`Feb 29`).
- **Idempotency & retries**: calling write/sync/install/uninstall twice produces same state; retrying after partial step failure resumes cleanly; `429`/transient timeout retries bounded times and stops.

## 5. Security & Trust Boundaries

- **Path traversal / ZipSlip / TarSlip**: `../etc/passwd`, absolute archive member `/tmp/evil`, symlink member escaping extract root.
- **Injection**: shell metacharacters (`; rm -rf`, `$(id)`, `' "`), SQL quotes (`' OR '1'='1`), HTML/XSS (`<script>`, `onerror=`), CSV formula prefix (`=CMD|`).
- **SSRF / redirects**: `127.0.0.1`, `::1`, `169.254.169.254`, `10.0.0.0/8`, public URL redirecting `302` to loopback.
- **Localhost web UI**: forged `Host` header (DNS rebinding), cross-origin `POST` (`Origin: https://evil.example`), invalid JSON `POST` returns `400` without overwriting config.
- **Secret redaction**: API key/token never echoed in `GET`, rendered HTML, logs, error messages, or exception tracebacks.
- **Auth & limits**: missing/expired/malformed token (`401`), wrong-role access (`403`), rate limit (`429`).

## 6. Concrete Tool Recipes

### Property-Based Testing — Python (`Hypothesis`)
Use for parsers, serializers, normalizers, redactors, and scoring helpers:

```python
from hypothesis import given, strategies as st

@given(st.text(), st.dictionaries(st.text(min_size=1, max_size=20), st.text()))
def test_frontmatter_roundtrip(body, meta):
    raw = dump_doc(meta, body)
    got_meta, got_body = parse_doc(raw)
    assert got_meta == meta
    assert got_body == body.replace("\r\n", "\n")

@given(st.text())
def test_normalize_is_idempotent_and_crash_free(raw):
    once = normalize_key(raw)
    assert normalize_key(once) == once
```

Pin every counterexample Hypothesis shrinks into an explicit `@pytest.mark.parametrize` regression case.

### Property-Based Testing — TypeScript (`fast-check`)

```typescript
import fc from "fast-check";

test("redactor never leaks generated tokens", () => {
  fc.assert(
    fc.property(fc.stringMatching(/^ghp_[A-Za-z0-9]{36}$/), (tok) => {
      const out = redactSecrets(`token=${tok}`);
      expect(out).not.toContain(tok);
    }),
  );
});
```

### HTTP Contract Suite (`hurl`)

```hurl
# Reject invalid Host header (DNS rebinding)
GET http://127.0.0.1:8765/api/config
Host: evil.example
HTTP 403

# Invalid update returns 400 and does not expose stored secrets
POST http://127.0.0.1:8765/api/config
Origin: http://127.0.0.1:8765
{"max_items": -5}
HTTP 400

GET http://127.0.0.1:8765/api/config
HTTP 200
[Asserts]
body not contains "sk-"
```

### Headless Browser E2E (`agent-browser` / Ephemeral Server Teardown)

```python
proc = subprocess.Popen(cmd, env=temp_data_env)
try:
    wait_until_ready(url, timeout=10.0)  # poll HTTP 200, never blind sleep
    # Run agent-browser snapshot/click/fill/reload/console assertions against url
    assert console_errors == []
    assert failed_requests == []
finally:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
```

## 7. Cross-OS Test Traps
- **Never patch `os.name`**: mutating `os.name` globally breaks `pathlib.Path` instantiation (`NotImplementedError`); pass `is_win=` explicitly or use `FakeWinPath`.
- **Never use `chmod(0o000)` to simulate unreadable files**: it is a no-op on Windows; mock `OSError`/`PermissionError` instead.
- **Bare git fixtures need `symbolic-ref HEAD refs/heads/main`**: otherwise `git clone` / `git push` rejects with non-fast-forward mismatches across runner defaults (`master` vs `main`).
- **`py_compile.compile(..., cfile=os.devnull)` fails on Python 3.9**: raises `FileExistsError`; compile into a `TemporaryDirectory()`.
- **Isolate `HOME`, `USERPROFILE`, and `XDG_STATE_HOME`**: prevent temp-home tests from reading or polluting real user configs or state files.
