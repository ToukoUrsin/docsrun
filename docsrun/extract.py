"""Find runnable items in a docs tree: Python blocks, shell commands, example scripts."""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*([A-Za-z0-9_+-]*)")
SHELL_LANGS = {"bash", "sh", "shell", "console", "zsh"}
PY_LANGS = {"python", "py", "python3"}
# Shell lines we run. Everything else (pip, pipx, git, make, source, ...) sets up an
# environment the sandbox already provides, so it is recorded as context, not run.
RUN_PREFIXES = ("openminion", "python examples/", "python3 examples/", "python -m openminion", "python3 -m openminion")
STATE_PREFIXES = ("export ", "cd ")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=\S*")
SKIP_DIRS = ("src/", "tests/", ".github/", "node_modules/")


@dataclass
class Item:
    id: str
    page: str
    line: int
    kind: str  # python | shell | example
    code: str
    heading: str = ""
    context: str = ""
    preamble: list[str] = field(default_factory=list)  # export/cd lines seen earlier on the page

    def to_dict(self) -> dict:
        return asdict(self)


def _id(page: str, line: int, code: str) -> str:
    return hashlib.sha1(f"{page}:{line}:{code}".encode()).hexdigest()[:10]


def _shell_commands(block: list[str], start: int) -> list[tuple[int, str]]:
    out, buf, first = [], "", start
    for offset, raw in enumerate(block):
        line = raw.rstrip()
        if not buf:
            first = start + offset
        if line.lstrip().startswith("$ "):
            line = line.lstrip()[2:]
        if buf:
            buf += " " + line.strip()
        else:
            buf = line.strip()
        if buf.endswith("\\"):
            buf = buf[:-1].rstrip()
            continue
        if buf and not buf.startswith("#"):
            out.append((first, buf))
        buf = ""
    if buf:
        out.append((first, buf))
    return out


def _strip_comment(cmd: str) -> str:
    # drop a trailing "  # comment" that is not inside quotes
    quote = None
    for i, ch in enumerate(cmd):
        if ch in "'\"":
            quote = None if quote == ch else (quote or ch)
        elif ch == "#" and quote is None and i > 0 and cmd[i - 1].isspace():
            return cmd[:i].rstrip()
    return cmd


def extract_page(root: Path, rel: str) -> list[Item]:
    lines = (root / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    items: list[Item] = []
    heading, para, preamble = "", [], []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = FENCE.match(line)
        if not m:
            if line.startswith("#"):
                heading, para = line.lstrip("#").strip(), []
            elif line.strip():
                para.append(line.strip())
                para = para[-6:]
            else:
                para = para if para else []
            i += 1
            continue
        indent, fence, lang = m.group(1), m.group(2), m.group(3).lower()
        body, j = [], i + 1
        while j < len(lines) and not lines[j].strip().startswith(fence):
            body.append(lines[j][len(indent):] if lines[j].startswith(indent) else lines[j])
            j += 1
        ctx = " ".join(para)[-600:]
        if lang in PY_LANGS:
            code = "\n".join(body).strip("\n")
            if code.strip():
                items.append(Item(_id(rel, i + 2, code), rel, i + 2, "python", code, heading, ctx, list(preamble)))
        elif lang in SHELL_LANGS:
            for ln, cmd in _shell_commands(body, i + 2):
                cmd = _strip_comment(cmd)
                if cmd.startswith(STATE_PREFIXES) or (ASSIGNMENT.match(cmd) and " " not in cmd.split("=", 1)[0]):
                    preamble.append(cmd)
                elif cmd.startswith(RUN_PREFIXES):
                    items.append(Item(_id(rel, ln, cmd), rel, ln, "shell", cmd, heading, ctx, list(preamble)))
        i = j + 1
        para = []
    return items


def example_scripts(root: Path) -> list[Item]:
    items = []
    for p in sorted((root / "examples").rglob("*.py")):
        text = p.read_text(encoding="utf-8", errors="replace")
        if "__main__" not in text:
            continue
        rel = str(p.relative_to(root))
        cmd = f"python {rel}"
        doc = re.search(r'^\s*"""(.*?)"""', text, re.S)
        items.append(Item(_id(rel, 1, cmd), rel, 1, "example", cmd, rel, (doc.group(1).strip() if doc else "")[:600]))
    return items


def extract_tree(root: Path, files: list[str] | None = None) -> list[Item]:
    root = Path(root)
    if files is None:
        files = sorted(str(p.relative_to(root)) for p in root.rglob("*.md"))
        files = [f for f in files if not f.startswith(SKIP_DIRS)]
    items: list[Item] = []
    for rel in files:
        items.extend(extract_page(root, rel))
    items.extend(example_scripts(root))
    return items
