"""Installs AgenticContext for the current user. Safe to rerun after `git pull`.

1. Regenerates the memory-archive skill from memory-engine/store.
2. Installs the pinned npm tools (package-lock.json) into node_modules/.
3. Sets AGENTIC_CONTEXT_DIR, CLAUDE_GLOBAL_DIR (compat alias), and APPFORGE_MEMORY_DIR (user env / shell profile
   and Claude Code settings); installs RTK, Trivy and Opengrep into ~/.local/bin, Opengrep's rules into
   ~/.cache/agentic-context, and launchers in ~/.local/bin for the language servers, `security-scan`, and `agent-memory`.
4. Runs rulesync, which writes rules, skills, MCP servers and hooks for every target in rulesync.jsonc.
5. Merges claude/settings.json into ~/.claude/settings.json and installs the Claude Code plugins it enables.

If npm, a tool release or the rules can't be fetched, the copies on this repo's `deps` release are used instead (deps.json holds
their names and checksums; scripts/update_deps.py refreshes them).
`--home DIR` writes the config into DIR instead of the real home and skips step 3 and plugin installs (for tests).
Needs Node 22.22+, Python 3.10+, git and a signed-in GitHub CLI; install.ps1 (Windows) or install.sh (macOS) sets these up.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
BACKUP_REPO = "MateuszM02/AgenticContext"
RULES = Path.home() / ".cache" / "agentic-context" / "opengrep-rules"
MANIFEST_REL = Path(".local") / "state" / "agentic-context" / "install-manifest.json"
SERVERS = {"typescript-language-server": "typescript-language-server", "pyright-langserver": "pyright"}  # command: package

if sys.platform == "darwin":
    for _p in ("/opt/homebrew/bin", "/usr/local/bin"):
        if os.path.isdir(_p) and _p not in os.environ.get("PATH", "").split(os.pathsep):
            os.environ["PATH"] = f"{_p}{os.pathsep}{os.environ.get('PATH', '')}"


def run(*cmd, **kw):
    exe = shutil.which(cmd[0]) or sys.exit(f"{cmd[0]} not found on PATH; run install.ps1 (Windows) or install.sh (macOS) first")
    return subprocess.run([exe, *cmd[1:]], check=True, **kw)


def out(*cmd):
    return run(*cmd, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def sha256(path, text=False):
    data = Path(path).read_bytes()
    return hashlib.sha256(data.replace(b"\r\n", b"\n") if text else data).hexdigest()  # text: same hash under autocrlf


def deps():
    return json.loads((REPO / "deps.json").read_text(encoding="utf-8"))


def fetch_backup(asset, digest, folder):
    run("gh", "release", "download", deps()["release"], "-R", BACKUP_REPO, "-p", asset, "-D", str(folder), "--clobber")
    path = Path(folder) / asset
    if sha256(path) != digest:
        sys.exit(f"checksum mismatch for the backup {asset}")
    return path


def bin_path(package, command):
    pkg = REPO / "node_modules" / package
    entry = json.loads((pkg / "package.json").read_text(encoding="utf-8"))["bin"]
    return pkg / (entry if isinstance(entry, str) else entry[command])


def ensure_node_modules():
    lock_file = REPO / "package-lock.json"
    lock_data = json.loads(lock_file.read_text(encoding="utf-8"))
    deprecated = [(k or "<root>", v.get("version"), v["deprecated"])
                  for k, v in lock_data.get("packages", {}).items() if isinstance(v, dict) and v.get("deprecated")]
    if deprecated:
        details = "; ".join(f"{k}@{ver}: {msg}" for k, ver, msg in deprecated[:5])
        sys.exit(f"refusing deprecated npm dependencies in package-lock.json: {details}")
    marker, lock = REPO / "node_modules" / ".lock-sha256", sha256(lock_file, text=True)
    if marker.exists() and marker.read_text(encoding="utf-8").strip() == lock:
        return
    try:
        run("npm", "ci", "--no-audit", "--no-fund", cwd=REPO)
    except subprocess.CalledProcessError:
        backup = deps()["node_modules"]
        if backup["lock_sha256"] != lock:
            sys.exit("npm ci failed, and the backup was built from a different package-lock.json")
        print("npm ci failed; using the backup copy from the deps release")
        shutil.rmtree(REPO / "node_modules", ignore_errors=True)
        with tempfile.TemporaryDirectory() as d:
            with zipfile.ZipFile(fetch_backup(backup["asset"], backup["sha256"], d)) as z:
                z.extractall(REPO)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(lock, encoding="utf-8")


def upsert_managed_block(path, body):
    """Writes or updates a managed AgenticContext block in a line-based file while preserving user lines."""
    start, end = "# >>> AgenticContext >>>", "# <<< AgenticContext <<<"
    block = f"{start}\n{body.strip()}\n{end}"
    existing = path.read_text(encoding="utf-8").replace("\r\n", "\n") if path.exists() else ""
    pattern = re.compile(rf"{re.escape(start)}\n.*?\n{re.escape(end)}", re.S)
    if pattern.search(existing):
        updated = pattern.sub(lambda _: block, existing, count=1)
    else:
        sep = "" if not existing or existing.endswith("\n") else "\n"
        updated = f"{existing}{sep}{block}\n"
    if not updated.endswith("\n"):
        updated += "\n"
    write_lf(path, updated)
    return path


def update_shell_profile(home, env_vars):
    """Writes or updates a managed AgenticContext env + PATH block in ~/.zshrc or ~/.bashrc."""
    profile = home / (".zshrc" if (sys.platform == "darwin" or "zsh" in os.environ.get("SHELL", "")) else ".bashrc")
    body = "\n".join([
        *(f'export {k}="{v}"' for k, v in env_vars.items()),
        'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$HOME/.local/bin:$PATH" ;; esac',
    ])
    return upsert_managed_block(profile, body)


def set_user_env(name, value):
    os.environ[name] = value
    if os.name == "nt":
        run("powershell", "-NoProfile", "-Command", f"[Environment]::SetEnvironmentVariable('{name}', '{value}', 'User')")


def user_bin():
    bin_dir = Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        run("powershell", "-NoProfile", "-Command",
            f"$p=[Environment]::GetEnvironmentVariable('Path','User'); if (($p -split ';') -notcontains '{bin_dir}') "
            f"{{[Environment]::SetEnvironmentVariable('Path', ($p.TrimEnd(';') + ';{bin_dir}'), 'User')}}")
    if str(bin_dir) not in os.environ["PATH"].split(os.pathsep):
        os.environ["PATH"] += os.pathsep + str(bin_dir)
    return bin_dir


def write_lf(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\r\n", "\n").encode("utf-8"))


def record_manifest(home, updates):
    path = home / MANIFEST_REL
    data = read_json(path)
    for k, v in updates.items():
        if isinstance(v, list):
            cur = list(data.get(k, []))
            for item in v:
                if item not in cur:
                    cur.append(item)
            data[k] = cur
        elif isinstance(v, dict) and isinstance(data.get(k), dict):
            data[k] = {**data[k], **v}
        else:
            data[k] = v
    write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return path


def launcher(bin_dir, command, program, script, flags=()):
    """Writes ~/.local/bin/<command> that runs `program [flags...] script args...`."""
    if os.name == "nt":
        args = " ".join([f'"{program}"', *flags, f'"{script}"'])
        (bin_dir / f"{command}.cmd").write_bytes(f"@{args} %*\r\n".encode("utf-8"))
    else:
        args = " ".join([shlex.quote(str(program)), *flags, shlex.quote(str(script))])
        target = bin_dir / command
        write_lf(target, f"#!/bin/sh\nexec {args} \"$@\"\n")
        target.chmod(0o755)


def link_commands(bin_dir):
    for command, package in SERVERS.items():
        launcher(bin_dir, command, "node", bin_path(package, command))
    launcher(bin_dir, "security-scan", sys.executable, REPO / "scripts" / "scan.py", flags=("-I",))
    launcher(bin_dir, "agent-memory", sys.executable, REPO / "scripts" / "memory_store.py", flags=("-I",))
    launcher(bin_dir, "agentic-doctor", sys.executable, REPO / "scripts" / "doctor.py", flags=("-I",))


def macos_asset(name, tag):
    v = tag.lstrip("v")
    arm = platform.machine().lower() in ("arm64", "aarch64")
    return {
        "rtk": "rtk-oss-aarch64-apple-darwin.tar.gz" if arm else "rtk-oss-x86_64-apple-darwin.tar.gz",
        "trivy": f"trivy_{v}_macOS-ARM64.tar.gz" if arm else f"trivy_{v}_macOS-64bit.tar.gz",
        "opengrep": "opengrep_osx_arm64" if arm else "opengrep_osx_x86",
    }.get(name)


def extract_tar_binary(archive_path, name, dest):
    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            parts = Path(member.name).parts
            if ".." in parts or Path(member.name).is_absolute():
                continue
            if Path(member.name).name == name:
                src = tf.extractfile(member)
                if src:
                    dest.write_bytes(src.read())
                    return
    sys.exit(f"{name}: binary not found in {archive_path.name}")


def ensure_tool(name, bin_dir):
    """Installs a pinned tool binary from deps.json (Windows or macOS) from its GitHub release."""
    tool = deps()["tools"][name]
    if shutil.which(name):
        try:
            if tool["tag"].lstrip("v") in out(name, "--version"):
                return
        except subprocess.CalledProcessError:
            pass
    if os.name == "nt":
        with tempfile.TemporaryDirectory() as d:
            try:
                run("gh", "release", "download", tool["tag"], "-R", tool["repo"], "-p", tool["asset"], "-D", d)
                path = Path(d) / tool["asset"]
            except subprocess.CalledProcessError:
                print(f"{name} release not reachable; using the backup copy from the deps release")
                path = fetch_backup(tool["backup"], tool["sha256"], d)
            if sha256(path) != tool["sha256"]:
                sys.exit(f"{name}: checksum mismatch for {path.name}")
            if path.suffix == ".zip":
                with zipfile.ZipFile(path) as z:
                    (bin_dir / f"{name}.exe").write_bytes(z.read(f"{name}.exe"))
            else:
                shutil.copyfile(path, bin_dir / f"{name}.exe")
        print(f"installed {name} {tool['tag']} to {bin_dir}")
        return f"{name}.exe"

    asset = macos_asset(name, tool["tag"]) if sys.platform == "darwin" else None
    if not asset or not shutil.which("gh"):
        print(f"note: install {name} {tool['tag']} from https://github.com/{tool['repo']}/releases")
        return None
    with tempfile.TemporaryDirectory() as d:
        try:
            digest = out("gh", "api", f"repos/{tool['repo']}/releases/tags/{tool['tag']}",
                         "--jq", f'.assets[] | select(.name=="{asset}") | .digest')
            run("gh", "release", "download", tool["tag"], "-R", tool["repo"], "-p", asset, "-D", d, "--clobber")
        except subprocess.CalledProcessError:
            print(f"note: install {name} {tool['tag']} from https://github.com/{tool['repo']}/releases")
            return None
        path = Path(d) / asset
        if digest.startswith("sha256:") and sha256(path) != digest.split(":", 1)[1]:
            sys.exit(f"{name}: checksum mismatch for {path.name}")
        target = bin_dir / name
        if asset.endswith(".tar.gz"):
            extract_tar_binary(path, name, target)
        else:
            shutil.copyfile(path, target)
        target.chmod(0o755)
    print(f"installed {name} {tool['tag']} to {bin_dir}")
    return target.name


def extract_rules(zip_path, dest, dirs):
    """Copies the rule YAML files of `dirs` from an opengrep-rules zip (with or without GitHub's top folder) to dest."""
    shutil.rmtree(dest, ignore_errors=True)
    dest_root = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            parts = [p for p in name.split("/") if p and p != "."]
            if not parts or name.startswith("/") or ".." in parts:
                continue
            parts = parts[1:] if len(parts) > 1 and parts[0] not in dirs else parts
            if parts[0] in dirs and name.endswith((".yaml", ".yml")) and ".test." not in name:
                target = (dest_root / Path(*parts)).resolve()
                if dest_root not in target.parents:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(name))


def ensure_rules(dest=RULES):
    rules = deps()["opengrep_rules"]
    if (dest / ".commit").is_file() and (dest / ".commit").read_text() == rules["commit"]:
        return
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "rules.zip"
        try:
            path.write_bytes(run("gh", "api", f"repos/{rules['repo']}/zipball/{rules['commit']}", capture_output=True).stdout)
        except subprocess.CalledProcessError:
            print("opengrep-rules not reachable; using the backup copy from the deps release")
            path = fetch_backup(rules["backup"], rules["sha256"], d)
        extract_rules(path, dest, rules["dirs"])
    (dest / ".commit").write_text(rules["commit"])


def strip_jsonc(text):
    """Strips // line comments, /* */ block comments, and trailing commas outside JSON strings."""
    no_comments, i, n, in_str, esc = [], 0, len(text), False, False
    while i < n:
        c = text[i]
        if in_str:
            no_comments.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True
            no_comments.append(c)
            i += 1
        elif text[i:i + 2] == "//":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif text[i:i + 2] == "/*":
            i += 2
            while i < n and text[i:i + 2] != "*/":
                i += 1
            i += 2
        else:
            no_comments.append(c)
            i += 1
    cleaned = "".join(no_comments)
    out, i, n, in_str, esc = [], 0, len(cleaned), False, False
    while i < n:
        c = cleaned[i]
        if in_str:
            out.append(c)
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            i += 1
        elif c == '"':
            in_str = True
            out.append(c)
            i += 1
        elif c == ",":
            j = i + 1
            while j < n and cleaned[j] in " \t\r\n":
                j += 1
            if j < n and cleaned[j] in "}]":
                i += 1
                continue
            out.append(c)
            i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def read_json(path):
    if not path.exists():
        return {}
    try:
        data = json.loads(strip_jsonc(path.read_text(encoding="utf-8")))
    except ValueError as e:
        sys.exit(f"{path}: invalid JSON/JSONC ({e})")
    if not isinstance(data, dict):
        sys.exit(f"{path}: expected a top-level JSON object")
    return data


def mcp_servers_of(data, path):
    servers = data.get("mcpServers")
    if servers is None:
        return {}
    if not isinstance(servers, dict):
        sys.exit(f"{path}: expected 'mcpServers' to be an object")
    return servers


def render_machine_rules(platform_name=None, which_fn=shutil.which):
    """Generates OS-accurate machine.md facts and local PATH tool inventory."""
    plat = platform_name or sys.platform
    tools = ("rg", "jq", "uv", "pwsh", "prettier", "ruff", "rtk", "gh", "node", "python3", "python")
    present = [f"`{c}`" for c in tools if which_fn(c)]
    missing = [f"`{c}`" for c in tools if not which_fn(c)]
    inv = "; ".join(p for p in (
        f"On PATH: {', '.join(present)}" if present else "",
        f"Not on PATH: {', '.join(missing)}" if missing else "",
    ) if p)

    lines = ["---", "root: false", "description: Facts about this machine", "---", "# This machine", ""]
    if plat == "darwin":
        lines.extend([
            "- macOS. Default shell is zsh; Homebrew binaries live under `/opt/homebrew/bin` or `/usr/local/bin`.",
            "- Terminal and Python/Node tooling use UTF-8 natively.",
            "- Quote paths with spaces and use forward slashes in Python and Node code; avoid hard-coding `/Users/<name>`.",
        ])
    elif plat.startswith("win"):
        lines.extend([
            "- Windows 11. Claude's shell tool is Git Bash; for cmdlets run `powershell -NoProfile -Command \"...\"`.",
            "- The console code page is not UTF-8. Set `PYTHONIOENCODING=utf-8` when Python reads or prints non-ASCII text.",
            "- Quote paths with spaces. Use forward slashes in Node and Python code, and never hard-code `C:\\Users\\<name>`.",
        ])
    else:
        lines.extend([
            "- Linux / POSIX. Default shell is POSIX sh/bash; user binaries live in `~/.local/bin`.",
            "- Quote paths with spaces and use forward slashes in Python and Node code.",
        ])
    if inv:
        lines.append(f"- {inv}.")
    return "\n".join(lines) + "\n"


def hook_command(script_name, fallback_json, extra_args=()):
    py = sys.executable.replace("\\", "/")
    extra = (" " + " ".join(extra_args)) if extra_args else ""
    if os.name == "nt":
        win_script = str(REPO / "hooks" / script_name)
        return f'if exist "{win_script}" ("{sys.executable}" -I "{win_script}"{extra}) else (echo {fallback_json})'
    return (f'd="${{AGENTIC_CONTEXT_DIR:-${{CLAUDE_GLOBAL_DIR:-{REPO.as_posix()}}}}}/hooks/{script_name}"; '
            f'if [ -f "$d" ]; then {shlex.quote(py)} -I "$d"{extra}; else echo \'{fallback_json}\'; fi')


def managed_permission_denies(target, home=None):
    """Returns deny strings generated from .rulesync/permissions.jsonc for `claudecode` or `antigravity-cli`."""
    perm_file = REPO / ".rulesync" / "permissions.jsonc"
    if not perm_file.is_file():
        return set()
    cfg = read_json(perm_file).get("permission") or {}
    tool_map = (
        {"read": "Read", "edit": "Edit", "write": "Write", "bash": "Bash"}
        if target == "claudecode"
        else {"read": "read_file", "edit": "write_file", "write": "write_file", "bash": "command"}
    )
    homes = {h.as_posix().rstrip("/") for h in ((home, home.resolve()) if home else (Path.home(), Path.home().resolve()))}
    denies = set()
    for cat, rules in cfg.items():
        if not isinstance(rules, dict):
            continue
        tname = tool_map.get(cat, cat)
        for pat, action in rules.items():
            if action != "deny":
                continue
            denies.add(f"{tname}({pat})")
            if target != "claudecode":
                if cat == "read":
                    if pat.startswith("~/"):
                        rel = pat[2:]
                        if rel.endswith("/**"):
                            rel = rel[:-3]
                        elif rel.endswith("/*"):
                            rel = rel[:-2]
                        for h in homes:
                            denies.add(f"{tname}({h}/{rel})")
                    elif pat.startswith("**/"):
                        denies.add(f"{tname}({pat[3:]})")
                elif cat == "bash":
                    stripped = pat.rstrip(" *")
                    if stripped:
                        denies.add(f"{tname}({stripped})")
                    tokens = pat.split()
                    esc = lambda s: re.sub(r"([.*+?^${}()|[\]\\])", r"\\\1", s)
                    body = " ".join(f"^{esc(t[:-1])}.*$" if t.endswith("*") else f"^{esc(t)}$" for t in tokens)
                    denies.add(f"{tname}(regex:{body})")
    return denies


def snapshot_user_permissions(data, managed_deny):
    """Captures pre-existing user allow, ask, and non-managed deny rules before rulesync overwrites them."""
    perms = data.get("permissions")
    if not isinstance(perms, dict):
        return {}
    snap = {}
    for key in ("allow", "ask", "deny"):
        vals = perms.get(key)
        if not isinstance(vals, list):
            continue
        kept = [v for v in vals if key != "deny" or v not in managed_deny]
        if kept:
            snap[key] = kept
    return snap


def restore_user_permissions(data, snap):
    if not snap:
        return
    perms = data.setdefault("permissions", {})
    for key, prev in snap.items():
        cur = perms.get(key) if isinstance(perms.get(key), list) else []
        perms[key] = [*prev, *[x for x in cur if x not in prev]]


def rulesync_generate(home):
    claude_mcp_file = home / ".claude.json"
    claude_settings_file = home / ".claude" / "settings.json"
    agy_mcp_file = home / ".gemini" / "config" / "mcp_config.json"
    agy_hooks_file = home / ".gemini" / "config" / "hooks.json"
    agy_cli_settings_file = home / ".gemini" / "antigravity-cli" / "settings.json"

    prev_claude_mcp = mcp_servers_of(read_json(claude_mcp_file), claude_mcp_file)
    prev_agy_mcp = mcp_servers_of(read_json(agy_mcp_file), agy_mcp_file)
    prev_agy_hooks = {k: v for k, v in read_json(agy_hooks_file).items() if k != "rulesync"}
    claude_data = read_json(claude_settings_file)
    prev_claude_perms = snapshot_user_permissions(claude_data, managed_permission_denies("claudecode"))
    agy_cli_data = read_json(agy_cli_settings_file)
    prev_agy_perms = snapshot_user_permissions(agy_cli_data, managed_permission_denies("antigravity-cli", home=home))
    managed_markers = ("pretool.py", "memory_commit.py", "precompact.py", "session_start.py", "session_end.py", "rtk hook claude")
    prev_claude_hooks = {}
    raw_claude_hooks = claude_data.get("hooks")
    if isinstance(raw_claude_hooks, dict):
        for ev, entries in raw_claude_hooks.items():
            if isinstance(entries, list):
                kept = [e for e in entries if not (
                    isinstance(e, dict) and any(
                        any(m in h.get("command", "") for m in managed_markers)
                        for h in (e.get("hooks") or []) if isinstance(h, dict)
                    )
                )]
                if kept:
                    prev_claude_hooks[ev] = kept

    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    run("node", str(bin_path("rulesync", "rulesync")), "generate", cwd=REPO, env=env)

    if (prev_claude_hooks or prev_claude_perms) and claude_settings_file.exists():
        cs = read_json(claude_settings_file)
        if prev_claude_hooks:
            cur_hooks = cs.get("hooks") if isinstance(cs.get("hooks"), dict) else {}
            for ev, entries in prev_claude_hooks.items():
                cur_hooks[ev] = [*entries, *(cur_hooks.get(ev) or [])]
            cs["hooks"] = cur_hooks
        restore_user_permissions(cs, prev_claude_perms)
        write_lf(claude_settings_file, json.dumps(cs, indent=2, ensure_ascii=False) + "\n")

    if prev_agy_perms and agy_cli_settings_file.exists():
        ag = read_json(agy_cli_settings_file)
        restore_user_permissions(ag, prev_agy_perms)
        write_lf(agy_cli_settings_file, json.dumps(ag, indent=2, ensure_ascii=False) + "\n")

    aiignore = REPO / ".rulesync" / ".aiignore"
    if aiignore.is_file():
        upsert_managed_block(home / ".gemini" / ".geminiignore", aiignore.read_text(encoding="utf-8"))

    for path, prev_servers in ((claude_mcp_file, prev_claude_mcp), (agy_mcp_file, prev_agy_mcp)):
        if prev_servers and path.exists():
            data = read_json(path)
            data["mcpServers"] = {**prev_servers, **mcp_servers_of(data, path)}
            write_lf(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    if agy_hooks_file.exists():
        hooks = read_json(agy_hooks_file)
        if isinstance(hooks.get("rulesync"), dict):
            for entry in hooks["rulesync"].get("PreToolUse", []):
                for h in entry.get("hooks", []):
                    if "pretool.py" in h.get("command", ""):
                        h["command"] = hook_command("pretool.py", '{"decision":"allow"}')
            for entry in hooks["rulesync"].get("PostToolUse", []):
                for h in entry.get("hooks", []):
                    if "memory_commit.py" in h.get("command", ""):
                        h["command"] = hook_command("memory_commit.py", "{}")
            for h in hooks["rulesync"].get("SessionStart", []):
                if isinstance(h, dict) and "session_start.py" in h.get("command", ""):
                    h["command"] = hook_command("session_start.py", "{}", extra_args=("--format", "agy"))
            for h in hooks["rulesync"].get("Stop", []):
                if isinstance(h, dict) and "session_end.py" in h.get("command", ""):
                    h["command"] = hook_command("session_end.py", "{}", extra_args=("--format", "agy"))
        merged_hooks = {**prev_agy_hooks, **hooks}
        write_lf(agy_hooks_file, json.dumps(merged_hooks, indent=2, ensure_ascii=False) + "\n")

    machine_md = render_machine_rules()
    for dest in (home / ".claude" / "rules" / "machine.md", home / ".gemini" / "config" / "rules" / "machine.md"):
        write_lf(dest, machine_md)


def stage_antigravity_plugin(home):
    """Installs AgenticContext as an Antigravity plugin and strips duplicate loose IDE configs."""
    scripts_dir = str(REPO / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import build_plugin  # type: ignore

    plugin_dir = home / ".gemini" / "config" / "plugins" / "agentic-context"
    build_plugin.build_plugin(plugin_dir)
    errs = build_plugin.validate_plugin(plugin_dir, run_agy_cli=False)
    if errs:
        sys.exit("invalid generated Antigravity plugin: " + "; ".join(errs))

    for p in (home / ".gemini" / "GEMINI.md", home / ".gemini" / "config" / "rules" / "machine.md"):
        if p.is_file() or p.is_symlink():
            p.unlink()

    skill_src = REPO / ".rulesync" / "skills"
    if skill_src.is_dir():
        for sd in skill_src.iterdir():
            if sd.is_dir():
                shutil.rmtree(home / ".gemini" / "config" / "skills" / sd.name, ignore_errors=True)

    agent_src = REPO / ".rulesync" / "subagents"
    if agent_src.is_dir():
        for af in agent_src.glob("*.md"):
            ap = home / ".gemini" / "config" / "agents" / af.name
            if ap.is_file() or ap.is_symlink():
                ap.unlink()

    agy_hooks_file = home / ".gemini" / "config" / "hooks.json"
    if agy_hooks_file.is_file():
        hdata = read_json(agy_hooks_file)
        hdata.pop("rulesync", None)
        if hdata:
            write_lf(agy_hooks_file, json.dumps(hdata, indent=2, ensure_ascii=False) + "\n")
        else:
            agy_hooks_file.unlink()

    agy_mcp_file = home / ".gemini" / "config" / "mcp_config.json"
    mcp_src = REPO / ".rulesync" / "mcp.jsonc"
    if agy_mcp_file.is_file() and mcp_src.is_file():
        managed = set(mcp_servers_of(read_json(mcp_src), mcp_src).keys())
        mdata = read_json(agy_mcp_file)
        servers = mcp_servers_of(mdata, agy_mcp_file)
        for name in managed:
            servers.pop(name, None)
        if servers:
            mdata["mcpServers"] = servers
            write_lf(agy_mcp_file, json.dumps(mdata, indent=2, ensure_ascii=False) + "\n")
        else:
            mdata.pop("mcpServers", None)
            if mdata:
                write_lf(agy_mcp_file, json.dumps(mdata, indent=2, ensure_ascii=False) + "\n")
            else:
                agy_mcp_file.unlink()

    return plugin_dir


def merge(base, extra):
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        elif isinstance(v, list) and isinstance(base.get(k), list):
            base[k] += [x for x in v if x not in base[k]]
        else:
            base[k] = v
    return base


def resolve_install_memory_dir(home, is_temp_home=False):
    scripts_dir = str(REPO / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import memory_store  # type: ignore

    env = ({k: v for k, v in os.environ.items() if k not in ("APPFORGE_MEMORY_DIR", "BACKUP321_COMMON_DIR")}
           if is_temp_home else None)
    return memory_store.resolve_default_memory_dir(home=home, env=env)


def statusline_command():
    py = sys.executable.replace("\\", "/")
    if os.name == "nt":
        win_script = str(REPO / "scripts" / "statusline.py")
        return f'if exist "{win_script}" ("{sys.executable}" -I "{win_script}")'
    return (f'd="${{AGENTIC_CONTEXT_DIR:-${{CLAUDE_GLOBAL_DIR:-{REPO.as_posix()}}}}}/scripts/statusline.py"; '
            f'[ ! -f "$d" ] || {shlex.quote(py)} -I "$d"')


def merge_claude_settings(home, memory_dir=None):
    path = home / ".claude" / "settings.json"
    current = read_json(path)
    extra = json.loads((REPO / "claude" / "settings.json").read_text(encoding="utf-8"))
    env = extra.setdefault("env", {})
    env["AGENTIC_CONTEXT_DIR"] = REPO.as_posix()
    env["CLAUDE_GLOBAL_DIR"] = REPO.as_posix()
    env["APPFORGE_MEMORY_DIR"] = (memory_dir or (REPO / "memory-engine" / "store")).as_posix()
    cur_sl = current.get("statusLine")
    cur_cmd = cur_sl.get("command") if isinstance(cur_sl, dict) else None
    if not isinstance(cur_sl, dict) or (isinstance(cur_cmd, str) and ("scripts/statusline.py" in cur_cmd or "scripts\\statusline.py" in cur_cmd)):
        extra["statusLine"] = {"type": "command", "command": statusline_command()}
    elif not isinstance(cur_sl, dict):
        extra["statusLine"] = {"type": "command", "command": statusline_command()}
    write_lf(path, json.dumps(merge(current, extra), indent=2, ensure_ascii=False) + "\n")
    return [p for p, on in extra.get("enabledPlugins", {}).items() if on]


def install_git_precommit(home):
    """Installs global git pre-commit hook (secret + email guard) and sets core.hooksPath in home/.gitconfig."""
    hooks_dir = home / ".config" / "agentic-context" / "git-hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_file = hooks_dir / "pre-commit"
    gitconfig = home / ".gitconfig"
    if gitconfig.is_file():
        prev = subprocess.run(["git", "config", "--file", str(gitconfig), "core.hooksPath"],
                              capture_output=True, text=True, check=False).stdout.strip()
        if prev and Path(prev).expanduser().resolve() != hooks_dir.resolve():
            print(f"note: replacing previous core.hooksPath ({prev}) in {gitconfig} with {hooks_dir.as_posix()}")
    py = shlex.quote(sys.executable.replace("\\", "/"))
    script = shlex.quote((REPO / "hooks" / "git_precommit.py").as_posix())
    write_lf(hook_file, f"#!/bin/sh\nexec {py} -I {script} \"$@\"\n")
    hook_file.chmod(0o755)
    run("git", "config", "--file", str(gitconfig), "core.hooksPath", hooks_dir.as_posix())
    return hooks_dir


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--home", type=Path, help="write config into this folder instead of the real home (tests)")
    ap.add_argument("--antigravity-plugin", action="store_true",
                    help="install Antigravity bundle as ~/.gemini/config/plugins/agentic-context/ without loose IDE duplicates")
    ap.add_argument("--with-git-hook", action="store_true",
                    help="install global git pre-commit hook (~/.config/agentic-context/git-hooks) in ~/.gitconfig")
    args = ap.parse_args()
    home = (args.home or Path.home()).resolve()
    memory_dir = resolve_install_memory_dir(home, bool(args.home))

    archive_index = REPO / ".rulesync" / "skills" / "memory-archive" / "references" / "INDEX.md"
    if not args.home or not archive_index.is_file():
        sys.path.insert(0, str(REPO / "scripts"))
        import build_archive
        build_archive.main()
    ensure_node_modules()
    installed_bins, installed_plugins, prof = [], [], None
    if not args.home:
        seed_store = REPO / "memory-engine" / "store"
        if memory_dir != seed_store and not memory_dir.exists() and seed_store.is_dir():
            shutil.copytree(seed_store, memory_dir)
            print(f"seeded synced memory store: {memory_dir}")
        env_vars = {
            "AGENTIC_CONTEXT_DIR": str(REPO),
            "CLAUDE_GLOBAL_DIR": str(REPO),
            "APPFORGE_MEMORY_DIR": str(memory_dir),
        }
        if os.name == "nt":
            for k, v in env_vars.items():
                set_user_env(k, v)
        else:
            for k, v in env_vars.items():
                os.environ[k] = v
            prof = update_shell_profile(home, env_vars)
            print(f"updated shell profile: {prof}")
        bin_dir = user_bin()
        for tool in deps()["tools"]:
            got = ensure_tool(tool, bin_dir)
            if got:
                installed_bins.append(got)
        ensure_rules()
        link_commands(bin_dir)
        ext = ".cmd" if os.name == "nt" else ""
        installed_bins.extend([f"{c}{ext}" for c in (*SERVERS, "security-scan", "agent-memory", "agentic-doctor")])
    rulesync_generate(home)
    if args.antigravity_plugin:
        agy_plugin_dir = stage_antigravity_plugin(home)
    else:
        agy_plugin_dir = None
        stale_plug = home / ".gemini" / "config" / "plugins" / "agentic-context"
        if stale_plug.exists():
            shutil.rmtree(stale_plug, ignore_errors=True)
            try:
                stale_plug.parent.rmdir()
            except OSError:
                pass
    plugins = merge_claude_settings(home, memory_dir)
    git_hooks_dir = install_git_precommit(home) if args.with_git_hook else None
    if not args.home and shutil.which("claude"):
        installed = out("claude", "plugin", "list")
        for p in plugins:
            if p not in installed:
                run("claude", "plugin", "install", p)
                installed_plugins.append(p)
    if not args.home:
        record_manifest(home, {
            "repo_dir": str(REPO),
            "env_vars": env_vars,
            "bin_files": installed_bins,
            "cache_dirs": [str(RULES)],
            "shell_profile": str(prof) if prof else None,
            "claude_plugins": installed_plugins,
            "antigravity_plugin": str(agy_plugin_dir) if agy_plugin_dir else None,
            "git_hooks_dir": str(git_hooks_dir) if git_hooks_dir else None,
        })
    print("\nDone. Restart Claude Code and Antigravity (IDE/CLI) so they pick up the changes.")
    print("First time on this machine: sign in to agensi via /mcp in Claude Code or MCP settings in Antigravity.")


if __name__ == "__main__":
    main()
