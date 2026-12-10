"""YAML frontmatter parsers and formatters for skills/agents and AppForge/hippo memory files."""
from __future__ import annotations

import json
import re
from pathlib import Path

UNESCAPES = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}
SCALAR_LOOKALIKE = re.compile(r"^(null|true|false|-?\d+(\.\d+)?)$")
MEMORY_UNESCAPES = {"\\": "\\", '"': '"', "n": "\n", "r": "\r"}


def split_frontmatter(text: str) -> tuple[dict, str]:
    """Splits optional YAML frontmatter from Markdown body text."""
    norm = text.replace("\r\n", "\n")
    if not norm.startswith("---\n"):
        return {}, norm.strip()
    end = norm.find("\n---\n", 4)
    if end == -1:
        if norm.rstrip().endswith("\n---"):
            end = norm.rstrip().rfind("\n---")
            fm_raw, body = norm[4:end], ""
        else:
            return {}, norm.strip()
    else:
        fm_raw, body = norm[4:end], norm[end + 5 :].strip()
    return parse_simple_yaml(fm_raw), body


def split_inline_list(inner: str) -> list[str]:
    """Splits a comma-separated inline YAML list while honoring quoted strings."""
    items, start, in_q, q_ch, i, n = [], 0, False, "", 0, len(inner)
    while i < n:
        ch = inner[i]
        if in_q:
            if q_ch == '"' and ch == "\\":
                i += 2
                continue
            if ch == q_ch:
                if q_ch == "'" and i + 1 < n and inner[i + 1] == "'":
                    i += 2
                    continue
                in_q = False
        elif ch in ('"', "'"):
            in_q, q_ch = True, ch
        elif ch == ",":
            items.append(inner[start:i])
            start = i + 1
        i += 1
    items.append(inner[start:])
    return items


def parse_yaml_scalar(raw: str):
    """Parses booleans, quoted strings, inline lists, or plain YAML scalars."""
    s = raw.strip()
    if s in ("true", "True"):
        return True
    if s in ("false", "False"):
        return False
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        return re.sub(r"\\([\s\S])", lambda m: UNESCAPES.get(m.group(1), m.group(0)), s[1:-1])
    if len(s) >= 2 and s.startswith("'") and s.endswith("'"):
        return s[1:-1].replace("''", "'")
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [parse_yaml_scalar(p) for p in split_inline_list(inner)]
    return s


def read_block_scalar(lines: list[str], start: int, parent_indent: int, style: str) -> tuple[str, int]:
    """Reads YAML folded (>/>-/+) or literal (|/|-/+) multiline block scalars."""
    block: list[str] = []
    block_indent: int | None = None
    i = start
    while i < len(lines):
        ln = lines[i]
        if not ln.strip():
            block.append("")
            i += 1
            continue
        ind = len(ln) - len(ln.lstrip(" "))
        if ind <= parent_indent:
            break
        if block_indent is None:
            block_indent = ind
        block.append(ln[min(len(ln), block_indent) :])
        i += 1
    while block and block[-1] == "":
        block.pop()
    if style.startswith(">"):
        paragraphs: list[str] = []
        cur: list[str] = []
        for ln in block:
            if ln == "":
                if cur:
                    paragraphs.append(" ".join(cur))
                    cur = []
                else:
                    paragraphs.append("")
            else:
                cur.append(ln.strip())
        if cur:
            paragraphs.append(" ".join(cur))
        val = "\n".join(paragraphs)
    else:
        val = "\n".join(block)
    return val, i


def parse_simple_yaml(text: str) -> dict:
    """Parses YAML frontmatter blocks including nested maps, block lists, and folded/literal scalars."""
    lines = text.splitlines()
    root: dict = {}
    stack: list[tuple[int, dict]] = [(-1, root)]
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        ind = len(raw) - len(raw.lstrip(" "))
        while len(stack) > 1 and ind <= stack[-1][0]:
            stack.pop()
        container = stack[-1][1]
        if ":" not in stripped or stripped.startswith("- "):
            i += 1
            continue
        k, v = stripped.split(":", 1)
        k, v_str = k.strip(), v.strip()
        if v_str in (">", ">-", ">+", "|", "|-", "|+"):
            val, i = read_block_scalar(lines, i + 1, ind, v_str)
            container[k] = val
            continue
        if v_str == "":
            j = i + 1
            while j < len(lines) and (not lines[j].strip() or lines[j].lstrip().startswith("#")):
                j += 1
            if j < len(lines):
                next_raw = lines[j]
                next_ind = len(next_raw) - len(next_raw.lstrip(" "))
                if next_ind >= ind and next_raw.lstrip().startswith("- "):
                    lst = []
                    i = j
                    while i < len(lines):
                        item_raw = lines[i]
                        if not item_raw.strip() or item_raw.lstrip().startswith("#"):
                            i += 1
                            continue
                        item_ind = len(item_raw) - len(item_raw.lstrip(" "))
                        if item_ind < ind or not item_raw.lstrip().startswith("- "):
                            break
                        lst.append(parse_yaml_scalar(item_raw.lstrip()[2:]))
                        i += 1
                    container[k] = lst
                    continue
            sub: dict = {}
            container[k] = sub
            stack.append((ind, sub))
            i += 1
            continue
        container[k] = parse_yaml_scalar(v_str)
        i += 1
    return root


def strip_frontmatter(text: str) -> str:
    """Returns only the Markdown body without YAML frontmatter."""
    _, body = split_frontmatter(text)
    return body


def fmt_yaml_val(v) -> str:
    """Formats a scalar/list value for YAML frontmatter output."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(json.dumps(str(x)) for x in v) + "]"
    s = str(v)
    return json.dumps(s) if any(c in s for c in ":#[]{}\"'") or s == "" else s


# ---- AppForge / hippo memory frontmatter codec ----

def escape_str(s: str) -> str:
    """Escapes a string for hippo YAML frontmatter when needed."""
    if re.search(r'[:#\[\]{},\n\r"\']', s) or s.strip() != s or s == "" or SCALAR_LOOKALIKE.match(s):
        escaped = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
        return f'"{escaped}"'
    return s


def unescape_quoted(body: str) -> str:
    """Unescapes backslash sequences inside a double-quoted hippo YAML string."""
    return re.sub(r"\\([\s\S])", lambda m: MEMORY_UNESCAPES.get(m.group(1), m.group(0)), body)


def parse_str(raw: str) -> str:
    """Parses a possibly double-quoted hippo YAML string scalar."""
    t = raw.strip()
    return unescape_quoted(t[1:-1]) if len(t) >= 2 and t.startswith('"') and t.endswith('"') else t


def split_memory_inline_list(inner: str) -> list[str]:
    """Splits a hippo inline YAML list honoring backslash-escaped double quotes."""
    items, start, in_quotes, i, n = [], 0, False, 0, len(inner)
    while i < n:
        ch = inner[i]
        if in_quotes and ch == "\\":
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            items.append(inner[start:i])
            start = i + 1
        i += 1
    items.append(inner[start:])
    return [parse_str(x) for x in items]


def parse_memory_val(raw: str):
    """Parses a hippo YAML frontmatter scalar or inline list value."""
    s = raw.strip()
    if s in ("null", "~", ""):
        return None
    if s == "true":
        return True
    if s == "false":
        return False
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return split_memory_inline_list(inner) if inner else []
    if len(s) >= 2 and s.startswith('"') and s.endswith('"'):
        return parse_str(s)
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def fmt_memory_val(v) -> str:
    """Formats a Python value for hippo YAML frontmatter output."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)
    if isinstance(v, list):
        return "[]" if not v else "[" + ", ".join(escape_str(str(x)) for x in v) + "]"
    return escape_str(str(v))


def parse_memory_md(path: Path) -> tuple[dict, str]:
    """Parses a hippo Markdown memory file into (frontmatter_dict, body_text)."""
    raw = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    parts = raw.split("---\n", 2)
    if len(parts) != 3:
        raise ValueError(f"invalid frontmatter in {path}")
    meta: dict = {}
    cur_list_key = None
    for line in parts[1].splitlines():
        if cur_list_key and line.startswith("  - "):
            meta[cur_list_key].append(parse_memory_val(line[4:]))
            continue
        cur_list_key = None
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        if v.strip() == "":
            meta[k] = []
            cur_list_key = k
        else:
            meta[k] = parse_memory_val(v)
    return meta, parts[2].strip()


def dump_memory_md(meta: dict, title: str, body: str) -> str:
    """Serializes metadata, title, and body into hippo Markdown format."""
    lines = ["---"]
    for k, v in meta.items():
        lines.append(f"{k}: {fmt_memory_val(v)}")
    lines.append("---")
    text = f"{title}\n\n{body}".strip() if body else title
    return "\n".join(lines) + f"\n\n{text}\n"
