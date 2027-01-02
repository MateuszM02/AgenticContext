"""Runs a command through bash, keeps the full log on disk and prints only a summary. Keeps the exit code.

On success: the last 10 lines. On failure: up to 40 lines that look like errors, then the last 20 lines.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

if len(sys.argv) < 2:
    print("usage: quiet.py <command>", file=sys.stderr)
    sys.exit(2)

cmd = sys.argv[1]
shell = shutil.which("bash") or shutil.which("sh") or "sh"
r = subprocess.run([shell, "-c", cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
text = r.stdout.decode("utf-8", errors="replace")
lines = text.splitlines()
uid_tag = f"-{os.getuid()}" if hasattr(os, "getuid") else ""
log_dir = os.path.join(tempfile.gettempdir(), f"claude-logs{uid_tag}")
if os.path.islink(log_dir):
    raise SystemExit("quiet.py: refusing symlink log directory")
os.makedirs(log_dir, mode=0o700, exist_ok=True)
if hasattr(os, "chmod") and os.name == "posix":
    try:
        os.chmod(log_dir, 0o700)
    except OSError:
        pass
log = os.path.join(log_dir, time.strftime("%Y%m%d-%H%M%S-") + f"{os.getpid()}-" + re.sub(r"\W+", "_", cmd)[:40] + ".log")
fd = os.open(log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    f.write(text)

# Lazily prune logs older than 7 days or beyond newest 100 files.
try:
    cutoff = time.time() - 7 * 86400
    entries = sorted(
        ((os.path.getmtime(os.path.join(log_dir, n)), os.path.join(log_dir, n)) for n in os.listdir(log_dir) if n.endswith(".log")),
        reverse=True,
    )
    for idx, (mt, fp) in enumerate(entries):
        if idx >= 100 or mt < cutoff:
            os.unlink(fp)
except OSError:
    pass

if r.returncode == 0:
    shown = lines[-10:]
else:
    errors = [l for l in lines[:-20] if re.search(r"error|fail|✖|not ok|assert|traceback|exception", l, re.I)]
    shown = errors[:40] + (["..."] if errors else []) + lines[-20:]
out = "\n".join(shown) + (f"\n[quiet] exit {r.returncode}, {len(lines)} lines, full log: {log.replace(os.sep, '/')}"
                          " (append '# raw' to the command for the full output)\n")
sys.stdout.buffer.write(out.encode("utf-8"))
sys.exit(r.returncode)
