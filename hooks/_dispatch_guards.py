"""Write-hygiene lint, privacy-leak warnings, and live personal-data-dir guards for hooks/dispatch.py."""
from __future__ import annotations

import fnmatch
import getpass
import json
import os
import re
import subprocess
from pathlib import Path

from agentic.guard import norm

READ_TOOLS = {"Read", "read_file", "view_file"}
WRITE_TOOLS = {
    "Edit",
    "Write",
    "MultiEdit",
    "NotebookEdit",
    "write_file",
    "write_to_file",
    "edit_file",
    "replace_file_content",
    "multi_replace_file_content",
}
CMD_TOOLS = {"Bash", "PowerShell", "Monitor", "run_command"}

_HYGIENE_SKIP_EXTS = {".md", ".txt", ".json", ".jsonc", ".toml", ".yaml", ".yml"}
_HARDCODED_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])(?:/Users/[A-Za-z0-9._-]+/|C:\\Users\\[A-Za-z0-9._-]+\\)")
_PY310_TOMLLIB_RE = re.compile(r"(?m)^import\s+tomllib\b")
_PY310_MATCH_RE = re.compile(r"(?m)^[ \t]*match\s+[^:\n]+:\s*$")
_LIVE_DATA_RE = re.compile(
    r"(?:/library/application support/backup321(?:/|$)|/appdata/local/backup321(?:/|$)"
    r"|%localappdata%[/\\]backup321(?:[/\\]|$)|(?:^|/)(?:users/[^/]+|home/[^/]+)/backup321(?:/|$))",
    re.I,
)
_LIVE_DATA_CMD_RE = re.compile(
    r"(?:(?:^|\s)(?:>>?|tee|cp|mv|rm|remove-item|set-content)\b|\bsed\s+-i)",
    re.I,
)
_LIVE_DATA_PATH_RE = re.compile(
    r"(?:library[/\\]application support[/\\]backup321|appdata[/\\]local[/\\]backup321"
    r"|%localappdata%[/\\]backup321|(?:~|\$HOME|\$\{HOME\}|/users/[^/\s'\"]+|/home/[^/\s'\"]+)[/\\]backup321)",
    re.I,
)

_BASE_LIVE_DATA_ALLOWED = (r"agentic-memory",)
_GENERIC_USERS = {"user", "root", "runner", "ubuntu", "admin", "administrator", "alice", "bob", "me", "default", "nobody", "guest", "test"}
_LOCAL_GUARDS_CACHE: tuple[str, int, dict] | None = None
_CONSUMER_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]+)@((?:gmail|googlemail|outlook|hotmail|icloud|protonmail|proton|pm|yahoo|live|wp|onet|o2|interia)\.[a-z]{2,})(?![A-Za-z0-9.-])",
    re.I,
)
_PHONE_CTX_RE = re.compile(
    r"(?i)\b(?:phone|tel|mobile|cell|whatsapp)[\"']?\s*[:=]\s*[\"']?(\+?\d[\d\s().-]{7,}\d)",
)
_IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]){11,30})\b")
_PESEL_CTX_RE = re.compile(r"(?i)\bpesel\b[^\n\d]{0,16}(\d{11})\b")
_PRIVATE_IP_RE = re.compile(
    r"(?<![\d.])((?:10(?:\.\d{1,3}){3}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}|192\.168(?:\.\d{1,3}){2}|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])(?:\.\d{1,3}){2}))(?![\d.])"
)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_DB_URL_CREDS_RE = re.compile(
    r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp|mssql)://[^:\s/'\"`<>]+:([^@\s/'\"`<>]{3,})@"
)
_INLINE_CRED_RE = re.compile(
    r"(?im)\b[A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD|PASSWD|PRIVATE_KEY|DATABASE_URL|WEBHOOK_URL)[\"']?\s*[:=]\s*([\"']?)([^\s\"'`,;)}#]{6,})\1"
)
_PLACEHOLDER_VAL_RE = re.compile(
    r"(?i)^(?:<|\{|\$|your[_-]|changeme|example|dummy|sample|placeholder|redacted|none|null|true|false|process\.env|os\.environ|os\.getenv|getenv|secrets\.|cfg\.get|config\.get|environ\.get|env\.|args\.)"
)
_CODE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*(?:\([^)]*\))?$")
_CD_SEG_RE = re.compile(r'^\s*cd\s+(?:"([^"]+)"|\'([^\']+)\'|([^\s;&|]+))\s*$')


def _local_guards_path() -> Path:
    override = os.environ.get("AGENTIC_LOCAL_GUARDS_FILE", "").strip()
    if override:
        return Path(override)
    cfg_root = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return cfg_root / "agentic-context" / "local-guards.json"


def _load_local_guards() -> dict:
    global _LOCAL_GUARDS_CACHE
    p = _local_guards_path()
    try:
        st = p.stat()
    except OSError:
        return {}
    key = str(p)
    if _LOCAL_GUARDS_CACHE and _LOCAL_GUARDS_CACHE[0] == key and _LOCAL_GUARDS_CACHE[1] == st.st_mtime_ns:
        return _LOCAL_GUARDS_CACHE[2]
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        cfg = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        cfg = {}
    _LOCAL_GUARDS_CACHE = (key, st.st_mtime_ns, cfg)
    return cfg


def _shared_memory_sub_re(cfg: dict | None = None) -> re.Pattern[str]:
    data = _load_local_guards() if cfg is None else cfg
    parts = list(_BASE_LIVE_DATA_ALLOWED)
    raw_extra = data.get("live_data_allowed_subdirs")
    if isinstance(raw_extra, list):
        for item in raw_extra:
            if not isinstance(item, str):
                continue
            cleaned = item.replace("\\", "/").strip("/")
            if not cleaned:
                continue
            escaped = re.escape(cleaned).replace(r"/", r"[/\\]")
            parts.append(escaped)
    return re.compile(r"backup321[/\\]common[/\\](?:" + "|".join(parts) + r")(?:[/\\]|$)", re.I)


def extract_target_and_text(ti: dict) -> tuple[str, str]:
    raw_p = str(
        ti.get("file_path")
        or ti.get("notebook_path")
        or ti.get("path")
        or ti.get("filePath")
        or ti.get("Path")
        or ti.get("AbsolutePath")
        or ti.get("TargetFile")
        or ""
    )
    chunks: list[str] = [
        ti[k] for k in ("content", "new_string", "new_source", "Content", "CodeContent", "Replacement", "ReplacementContent")
        if isinstance(ti.get(k), str) and ti.get(k)
    ]
    for k in ("edits", "ReplacementChunks"):
        items = ti.get(k)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            chunks.extend(
                item[sk] for sk in ("new_string", "ReplacementContent", "Replacement")
                if isinstance(item.get(sk), str) and item.get(sk)
            )
    return raw_p, "\n".join(chunks)


def _find_repo_lint_cfg(target_path: str, cwd: str) -> Path | None:
    starts = ([Path(norm(target_path, cwd)).parent] if target_path else []) + ([Path(norm(cwd))] if cwd else [])
    seen: set[Path] = set()
    for start in starts:
        cur = start
        for _ in range(6):
            if cur in seen:
                break
            seen.add(cur)
            cand = cur / ".agentic-lint.json"
            if cand.is_file():
                return cand
            if (cur / ".git").exists() or cur.parent == cur:
                break
            cur = cur.parent
    return None


def _check_py39_compat(p_low: str, base: str, text: str, repo_root: Path) -> str | None:
    if os.environ.get("AGENTIC_ALLOW_PY310") == "1":
        return None
    repo_low = norm(str(repo_root)).lower().rstrip("/")
    is_py39_dir = (
        "/agenticcontext/scripts/" in p_low
        or ("/agenticcontext/.rulesync/skills/" in p_low and "/scripts/" in p_low)
        or p_low.startswith(f"{repo_low}/scripts/")
        or (p_low.startswith(f"{repo_low}/.rulesync/skills/") and "/scripts/" in p_low)
    )
    if not is_py39_dir:
        return None
    if _PY310_TOMLLIB_RE.search(text) and "try:" not in text:
        return f"unguarded `import tomllib` in Python 3.9-compatible {base}; guard with try/except (or set AGENTIC_ALLOW_PY310=1)."
    if _PY310_MATCH_RE.search(text):
        return f"Python 3.10+ match/case in Python 3.9-compatible {base} (or set AGENTIC_ALLOW_PY310=1)."
    return None


def _check_repo_lint_rules(raw_p: str, p_low: str, base: str, text: str, cwd: str) -> str | None:
    cfg_path = _find_repo_lint_cfg(raw_p, cwd)
    if cfg_path is None:
        return None
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        rules = cfg.get("rules") if isinstance(cfg, dict) else None
        if not isinstance(rules, list):
            return None
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            glob_pat = str(rule.get("glob") or "*").lower()
            pat = str(rule.get("pattern") or "")
            if pat and (fnmatch.fnmatch(base, glob_pat) or fnmatch.fnmatch(p_low, glob_pat)) and re.search(pat, text):
                return f"{base}: {rule.get('message') or f'matched repo lint rule {pat!r}'}"
    except Exception:
        pass
    return None


def check_write_hygiene(ti: dict, cwd: str, repo_root: Path) -> str | None:
    raw_p, text = extract_target_and_text(ti)
    if not raw_p or not text:
        return None
    p_low = norm(raw_p, cwd).lower()
    base = os.path.basename(p_low)
    ext = os.path.splitext(base)[1]
    is_test = base.startswith(("test_", "verify_")) or base.endswith("_test.py")

    if os.environ.get("AGENTIC_ALLOW_HOME_PATHS") != "1" and ext not in _HYGIENE_SKIP_EXTS and not is_test:
        if _HARDCODED_HOME_RE.search(text):
            return f"hardcoded user home path in {base}; use Path.home()/os.path.expanduser (or set AGENTIC_ALLOW_HOME_PATHS=1)."
    if ext == ".py":
        py_hit = _check_py39_compat(p_low, base, text, repo_root)
        if py_hit:
            return py_hit
    return _check_repo_lint_rules(raw_p, p_low, base, text, cwd)


def _valid_iban(raw: str) -> bool:
    s = raw.replace(" ", "").upper()
    if not (15 <= len(s) <= 34) or not s[:2].isalpha() or not s[2:4].isdigit():
        return False
    rearranged = s[4:] + s[:4]
    acc = 0
    for ch in rearranged:
        if ch.isdigit():
            acc = (acc * 10 + ord(ch) - 48) % 97
        elif "A" <= ch <= "Z":
            acc = (acc * 100 + (ord(ch) - 55)) % 97
        else:
            return False
    return acc == 1


def _valid_pesel(digits: str) -> bool:
    if len(digits) != 11 or not digits.isdigit():
        return False
    month = int(digits[2:4])
    day = int(digits[4:6])
    valid_month = any(lo <= month <= hi for lo, hi in ((1, 12), (21, 32), (41, 52), (61, 72), (81, 92)))
    if not valid_month or not (1 <= day <= 31):
        return False
    weights = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
    s = sum(int(digits[i]) * weights[i] for i in range(10))
    return (10 - (s % 10)) % 10 == int(digits[10])


def _valid_private_ip(ip: str) -> bool:
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return False
    return all(0 <= n <= 255 for n in nums) and ip not in ("127.0.0.1", "0.0.0.0")


def _os_usernames() -> list[str]:
    names: list[str] = []
    home_name = Path.home().name
    if home_name and home_name.lower() not in _GENERIC_USERS and len(home_name) >= 3:
        names.append(home_name)
    try:
        u = getpass.getuser()
        if u and u.lower() not in _GENERIC_USERS and len(u) >= 3 and u.lower() not in {n.lower() for n in names}:
            names.append(u)
    except Exception:
        pass
    return names


def _filter_privacy_lines(text: str, data: dict) -> str:
    allow_strs = [s for s in (data.get("private_allowlist_strings") or []) if isinstance(s, str) and s]
    lines: list[str] = []
    for ln in text.splitlines():
        if "privacy-ok" in ln.lower():
            continue
        for s in allow_strs:
            if s in ln:
                ln = ln.replace(s, "")
        if ln.strip():
            lines.append(ln)
    return "\n".join(lines)


def _check_privacy_pii(filtered: str) -> str | None:
    for uname in _os_usernames():
        eu = re.escape(uname)
        pat = rf"(?i)(?<![A-Za-z0-9_])(?:/(?:users|home)/{eu}|(?:/mnt)?/c/users/{eu}|c:[/\\]users[/\\]{eu})(?:[/\\]|$|[\s\"'`,;)])"
        if re.search(pat, filtered):
            return "local OS user path detected (add `privacy-ok` or AGENTIC_ALLOW_PRIVATE_DETAILS=1 if intended)."
    for m in _CONSUMER_EMAIL_RE.finditer(filtered):
        dom = m.group(2).lower()
        if not (dom.endswith("users.noreply.github.com") or dom.startswith("example.") or dom == "localhost"):
            return f"personal email address ({m.group(1)[:2]}***@{dom}) in non-ignored repo file (add `privacy-ok` if intended)."
    if _PHONE_CTX_RE.search(filtered):
        return "phone number detected in non-ignored repo file (add `privacy-ok` if intended)."
    if any(_valid_iban(m.group(1)) for m in _IBAN_RE.finditer(filtered)):
        return "valid IBAN detected in non-ignored repo file (add `privacy-ok` if intended)."
    if any(_valid_pesel(m.group(1)) for m in _PESEL_CTX_RE.finditer(filtered)):
        return "valid PESEL identifier detected in non-ignored repo file (add `privacy-ok` if intended)."
    for m in _PRIVATE_IP_RE.finditer(filtered):
        if _valid_private_ip(m.group(1)):
            return f"private LAN IP ({m.group(1)}) in non-ignored repo file (add `privacy-ok` if intended)."
    return None


def _check_privacy_secrets(filtered: str, data: dict) -> str | None:
    if _JWT_RE.search(filtered):
        return "JWT token detected in non-ignored repo file (add `privacy-ok` if intended)."
    if _DB_URL_CREDS_RE.search(filtered):
        return "database URL with embedded password in non-ignored repo file (add `privacy-ok` if intended)."
    for m in _INLINE_CRED_RE.finditer(filtered):
        val = m.group(2)
        if _PLACEHOLDER_VAL_RE.search(val) or (not m.group(1) and _CODE_IDENT_RE.match(val)):
            continue
        return "inline credential assignment detected in non-ignored repo file (add `privacy-ok` if intended)."
    for term in (data.get("private_terms") or []):
        if isinstance(term, str) and len(term.strip()) >= 3 and re.search(rf"(?i)\b{re.escape(term.strip())}\b", filtered):
            return "configured private_terms match in non-ignored repo file (add `privacy-ok` if intended)."
    return None


def check_privacy_text(text: str, cfg: dict | None = None) -> str | None:
    """Scans newly written text for private paths, PII, LAN IPs, inline secrets, or local private_terms."""
    if not text:
        return None
    data = _load_local_guards() if cfg is None else cfg
    filtered = _filter_privacy_lines(text, data)
    if not filtered:
        return None
    return _check_privacy_pii(filtered) or _check_privacy_secrets(filtered, data)


def _resolve_target_path(raw_p: str, cwd: str) -> Path:
    p = Path(os.path.expandvars(os.path.expanduser(raw_p)))
    if not p.is_absolute() and cwd:
        p = Path(os.path.expandvars(os.path.expanduser(cwd))) / p
    try:
        return p.resolve()
    except OSError:
        return Path(norm(raw_p, cwd))


def _find_git_root(target_path: Path) -> Path | None:
    try:
        resolved = target_path.resolve()
    except OSError:
        resolved = target_path
    cur = resolved if resolved.is_dir() else resolved.parent
    while True:
        if (cur / ".git").exists():
            return cur
        if cur.parent == cur:
            return None
        cur = cur.parent


def check_privacy_leak(ti: dict, cwd: str) -> str | None:
    """Warns (`ask`) when editing a non-ignored git repo file with private details or inline secrets."""
    if os.environ.get("AGENTIC_ALLOW_PRIVATE_DETAILS") == "1":
        return None
    raw_p, text = extract_target_and_text(ti)
    if not raw_p or not text:
        return None
    target = _resolve_target_path(raw_p, cwd)
    git_root = _find_git_root(target)
    if git_root is None:
        return None
    cfg = _load_local_guards()
    allow_repos = {r.lower() for r in (cfg.get("private_allowlist_repos") or []) if isinstance(r, str)}
    if git_root.name.lower() in allow_repos:
        return None
    hit = check_privacy_text(text, cfg)
    if not hit:
        return None
    try:
        rel = target.resolve().relative_to(git_root.resolve()).as_posix()
    except (OSError, ValueError):
        rel = str(target)
    try:
        chk = subprocess.run(
            ["git", "-C", str(git_root), "check-ignore", "-q", "--", rel],
            capture_output=True,
            timeout=3,
        )
        if chk.returncode == 0:
            return None
    except Exception:
        pass
    return hit


def is_protected_live_data(path_str: str) -> bool:
    return bool(path_str and not _shared_memory_sub_re().search(path_str) and _LIVE_DATA_RE.search(path_str))


def check_live_personal_data(tool: str, ti: dict, cwd: str) -> str | None:
    if os.environ.get("AGENTIC_ALLOW_LIVE_DATA") == "1":
        return None
    if tool in WRITE_TOOLS:
        raw_p, _ = extract_target_and_text(ti)
        p = norm(raw_p, cwd)
        if is_protected_live_data(p):
            return f"writing to live personal data dir ({p}) is blocked; set AGENTIC_ALLOW_LIVE_DATA=1 if intended."
        return None
    if tool not in CMD_TOOLS:
        return None
    cmd = str(ti.get("CommandLine") if "CommandLine" in ti else ti.get("command") or "")
    shared_re = _shared_memory_sub_re()
    cur_dir = cwd or ""
    for seg in re.split(r"(?:&&|\|\||[;|\n])+", cmd):
        m_cd = _CD_SEG_RE.match(seg)
        if m_cd:
            raw_cd = m_cd.group(1) or m_cd.group(2) or m_cd.group(3)
            cur_dir = raw_cd if (raw_cd.startswith(("~", "/", "$", "%")) or ":" in raw_cd[:3]) else f"{cur_dir}/{raw_cd}"
            continue
        if _LIVE_DATA_CMD_RE.search(seg):
            if _LIVE_DATA_PATH_RE.search(seg) and _LIVE_DATA_PATH_RE.search(shared_re.sub("", seg)):
                return "modifying live backup321 personal data dir via shell is blocked; set AGENTIC_ALLOW_LIVE_DATA=1 if intended."
            if cur_dir and _LIVE_DATA_PATH_RE.search(cur_dir) and _LIVE_DATA_PATH_RE.search(shared_re.sub("", cur_dir)):
                return "modifying live backup321 personal data dir via shell is blocked; set AGENTIC_ALLOW_LIVE_DATA=1 if intended."
    return None


def _strip_dot_slash(path_s: str) -> str:
    norm_s = path_s.replace("\\", "/")
    stripped = False
    while norm_s.startswith("./"):
        norm_s = norm_s[2:]
        stripped = True
    if stripped:
        norm_s = norm_s.lstrip("/")
    return norm_s


def _match_scope_glob(rel: str, pat: str) -> bool:
    rel_raw, pat_raw = rel.replace("\\", "/"), pat.replace("\\", "/")
    if pat_raw in (".", "./"):
        pat_raw = "**"
    rel_n, pat_n = _strip_dot_slash(rel_raw), _strip_dot_slash(pat_raw)
    if os.name == "nt":
        rel_n, pat_n = rel_n.lower(), pat_n.lower()
    if not pat_n:
        return False
    has_meta = any(c in pat_n for c in "*?[")
    if pat_n.endswith("/") and not has_meta:
        return rel_n.startswith(pat_n)
    if pat_n.endswith("/"):
        pat_n += "**"
    if pat_n.startswith("/") != rel_n.startswith("/"):
        return False
    p_segs: list[str] = []
    for s in pat_n.split("/"):
        if not s or (s == "**" and p_segs and p_segs[-1] == "**"):
            continue
        p_segs.append(s)
    if not p_segs:
        return False
    r_segs = [s for s in rel_n.split("/") if s]
    require_child = len(p_segs) > 1 and p_segs[-1] == "**"
    dp = [False] * (len(r_segs) + 1)
    dp[0] = True
    for idx, ps in enumerate(p_segs):
        if ps == "**" and require_child and idx == len(p_segs) - 1:
            nxt = [False] * (len(r_segs) + 1)
            for j in range(1, len(r_segs) + 1):
                nxt[j] = dp[j - 1] or nxt[j - 1]
            dp = nxt
        elif ps == "**":
            for j in range(1, len(r_segs) + 1):
                dp[j] = dp[j] or dp[j - 1]
        else:
            nxt = [False] * (len(r_segs) + 1)
            for j in range(1, len(r_segs) + 1):
                nxt[j] = dp[j - 1] and fnmatch.fnmatchcase(r_segs[j - 1], ps)
            dp = nxt
    return dp[len(r_segs)]


def _resolve_abs_pattern(pat_n: str) -> str:
    parts = pat_n.split("/")
    static_end = next((i for i, part in enumerate(parts) if any(c in part for c in "*?[")), len(parts))
    if static_end == 0:
        return pat_n
    prefix = "/".join(parts[:static_end]) or "/"
    tail = parts[static_end:]
    try:
        resolved = Path(prefix).resolve().as_posix().rstrip("/")
    except OSError:
        return pat_n
    return f"{resolved}/{'/'.join(tail)}" if tail else (resolved + ("/" if pat_n.endswith("/") else ""))


def check_scope_lock(ti: dict, cwd: str) -> tuple[str, str] | None:
    """Opt-in scope lock guard: warns (`ask`) or blocks (`deny`) edits outside `.agentic-scope.json`."""
    if os.environ.get("AGENTIC_ALLOW_OUT_OF_SCOPE") == "1":
        return None
    raw_p, _ = extract_target_and_text(ti)
    if not raw_p:
        return None
    target_res = _resolve_target_path(raw_p, cwd)
    env_scope = os.environ.get("AGENTIC_SCOPE_FILE", "").strip()
    if env_scope:
        scope_path = _resolve_target_path(env_scope, cwd)
        if not scope_path.is_file():
            return None
        scope_root = _find_git_root(scope_path) or scope_path.parent
    else:
        git_root = _find_git_root(target_res) or (_find_git_root(_resolve_target_path(cwd, "")) if cwd else None)
        if git_root is None:
            return None
        scope_path = git_root / ".agentic-scope.json"
        if not scope_path.is_file():
            return None
        scope_root = git_root
    try:
        cfg = json.loads(scope_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = None
    if not isinstance(cfg, dict):
        return ("ask", f"invalid scope lock JSON in {scope_path.name}; fix or set AGENTIC_ALLOW_OUT_OF_SCOPE=1.")
    mode = "deny" if str(cfg.get("mode") or "ask").lower() == "deny" else "ask"
    try:
        if target_res == scope_path.resolve():
            return (mode, f"editing active scope lock {scope_path.name} requires confirmation (or set AGENTIC_ALLOW_OUT_OF_SCOPE=1).")
    except OSError:
        pass
    raw_allowed = cfg.get("allowed_paths")
    if raw_allowed is not None and not isinstance(raw_allowed, list):
        return (mode, f"invalid allowed_paths in {scope_path.name}; expected list.")
    allowed = [p for p in (raw_allowed or []) if isinstance(p, str) and p.strip()]
    if not allowed:
        return None
    try:
        rel, in_root = target_res.relative_to(scope_root.resolve()).as_posix(), True
    except (OSError, ValueError):
        rel, in_root = target_res.as_posix(), False
    target_posix = target_res.as_posix()
    for pat in allowed:
        pat_n = pat.replace("\\", "/")
        is_abs = pat_n.startswith("/") or (len(pat_n) >= 3 and pat_n[1:3] == ":/")
        cand = _resolve_abs_pattern(pat_n) if is_abs else pat_n
        if (is_abs or in_root) and _match_scope_glob(target_posix if is_abs else rel, cand):
            return None
    return (mode, f"{rel} is outside {scope_path.name} allowed_paths (update scope or set AGENTIC_ALLOW_OUT_OF_SCOPE=1).")
