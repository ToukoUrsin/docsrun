"""The strongest no-agent baseline: one model call with the same facts, no tools, no checking."""
from __future__ import annotations

import json
import time
import urllib.request

from .extract import Item
from .investigate import RULES, item_prompt, parse_verdict, runs_example
from .sandbox import ModelEndpoint, PageSandbox

ONESHOT_RULES = ("You diagnose one failing example from the OpenMinion 0.1.25 docs. You have no tools: decide from the "
                 "facts given. Answer with JSON only: "
                 '{"category": ..., "explanation": ..., "evidence": ..., "fixed_code": ...}\n\n'
                 + RULES.replace("Find out why with the tools; do not guess.", "")
                 .replace(" Check it\nwith run_candidate before you answer.", ""))


def ask(endpoint: ModelEndpoint, item: Item, run: dict, help_text: str = "", timeout: float = 240,
        history: list | None = None, changed: list[str] | None = None, setup_log: list[dict] | None = None) -> dict:
    """Same facts as the agent gets from get_case (including the CLI help text), one call, no tools."""
    body = {"model": endpoint.model, "messages": [
        {"role": "system", "content": ONESHOT_RULES},
        {"role": "user", "content": item_prompt(item, run, help_text, history, changed, setup_log)},
    ]}
    req = urllib.request.Request(endpoint.base_url.rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {endpoint.api_key}", "content-type": "application/json"})
    t = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            rid = r.headers.get("x-request-id", "")
            data = json.loads(r.read())
        text = data["choices"][0]["message"].get("content") or ""
        v = parse_verdict(text)
        return {"id": item.id, "verdict": v.model_dump() if v else None, "raw_text": text[-1500:], "request_id": rid,
                "usage": data.get("usage", {}), "seconds": round(time.time() - t, 1)}
    except Exception as exc:  # noqa: BLE001
        return {"id": item.id, "verdict": None, "error": f"{type(exc).__name__}: {str(exc)[:300]}", "seconds": round(time.time() - t, 1)}


def check_fix(sb: PageSandbox, item: Item, fixed_code: str) -> dict:
    r = sb.run_python(fixed_code, preamble=item.preamble) if item.kind == "python" else sb.run_shell(fixed_code, preamble=item.preamble)
    return {**r.to_dict(), "runs_example": runs_example(item.kind, item.code, fixed_code)}
