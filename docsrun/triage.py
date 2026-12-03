"""Rules that explain the obvious failures without a model. Whatever they cannot place goes to the agent."""
from __future__ import annotations

import ast
import re

from .extract import Item

PLACEHOLDER = re.compile(
    r"<[A-Za-z][A-Za-z0-9_.-]*>"                     # <session-id>
    r"|/path/to\b|/absolute/path\b"                  # /path/to/...
    r"|\b(?:TASK|TASK_ID|AGENT|RUN_ID|SESSION_ID|RETURNED_ID|RETURNED_VERSION|SCHEDULER_\w+|FULL_VERSION_HASH|[A-Z]+_AGENT)\b"
)
RULES: list[tuple[str, re.Pattern, str]] = [
    ("needs_terminal", re.compile(r"requires a TTY|needs an interactive terminal|Setup cancelled|not a terminal|isatty", re.I),
     "Needs an interactive terminal; the sandbox has none."),
    ("needs_service", re.compile(r"Missing credential|Export [A-Z_]+_API_KEY|support is not installed\. Install OpenMinion with the|"
                                 r"Name or service not known|Connection refused|docker: command not found", re.I),
     "Needs a credential, an optional extra or a network service the sandbox does not have."),
]


def triage(item: Item, run: dict) -> dict | None:
    """Return a verdict for failures with an unambiguous cause, else None."""
    out = run.get("output", "")
    if run.get("timed_out") and re.search(r"Serving .* at http|Listening on|Uvicorn running|Press Ctrl", out):
        return {"category": "needs_terminal", "explanation": "Starts a long-running server; it was still serving when stopped.",
                "evidence": _line(out, r"Serving|Listening|running|Ctrl"), "by": "rule:server"}
    for cat, pat, why in RULES:
        if pat.search(out):
            return {"category": cat, "explanation": why, "evidence": _line(out, pat.pattern), "by": f"rule:{cat}"}
    name = _undefined_name(item, out)
    if name:
        return {"category": "fragment", "by": "rule:fragment",
                "explanation": f"A partial snippet: it uses {name!r} without creating it, so it shows a pattern rather than a runnable example.",
                "evidence": _line(out, r"NameError")}
    m = PLACEHOLDER.search(item.code)
    if m:
        return {"category": "placeholder", "explanation": f"Contains the placeholder {m.group(0)!r}, which the reader replaces.",
                "evidence": m.group(0), "by": "rule:placeholder"}
    return None


def _bound_names(code: str) -> set[str] | None:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
    return names


def _undefined_name(item: Item, out: str) -> str | None:
    """A Python block that fails with NameError on a name it never binds is a fragment, not a broken example."""
    if item.kind != "python":
        return None
    m = re.search(r"NameError: name '(\w+)' is not defined", out)
    bound = _bound_names(item.code) if m else None
    return m.group(1) if m and bound is not None and m.group(1) not in bound else None


def _line(text: str, pattern: str) -> str:
    for line in text.splitlines():
        if re.search(pattern, line, re.I):
            return line.strip()[:240]
    return ""
