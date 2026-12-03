"""Turn a review run into what the site serves: numbers.json (every number the site and README show),
report.json (the list) and one record per item. Run on the final commit; the site reads nothing else."""
from __future__ import annotations

import json
import subprocess
from collections import Counter
from pathlib import Path

CATEGORY_NAMES = {
    "doc_bug": "Docs are wrong for 0.1.25",
    "runtime_bug": "OpenMinion itself misbehaves",
    "model_output": "Model answer did not fit",
    "depends_on_earlier": "Needs an earlier step",
    "fragment": "Partial snippet, not meant to run alone",
    "placeholder": "Has a value to fill in",
    "needs_service": "Needs a key, service or extra",
    "needs_terminal": "Interactive or long-running",
    "unclear": "Cause unclear",
    "unexplained": "No verdict",
}
ORDER = list(CATEGORY_NAMES)


def _fix_ok(block: dict | None) -> bool:
    return bool(block and (block.get("fix_check") or {}).get("ok"))


def _git(*args: str, cwd: Path) -> str:
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def publish(review_path: Path, baseline_path: Path | None, out_dir: Path, labels_path: Path | None = None) -> dict:
    rv = json.loads(review_path.read_text())
    recs = [r for r in rv["records"] if r.get("type") == "item"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "items").mkdir(exist_ok=True)

    failed = [r for r in recs if not r["run"]["ok"]]
    cat = lambda r: (r.get("verdict") or {}).get("category", "unexplained")  # noqa: E731
    by_cat = Counter(cat(r) for r in failed)
    by_source = Counter(((r.get("verdict") or {}).get("by") or "none").split(":")[0] for r in failed)
    agent_items = [r for r in failed if r.get("agent")]
    one_items = [r for r in failed if r.get("oneshot")]
    agent_fixes = [r for r in agent_items if (r["agent"].get("verdict") or {}).get("fixed_code")]
    one_fixes = [r for r in one_items if (r["oneshot"].get("verdict") or {}).get("fixed_code")]
    agree = [r for r in agent_items if r.get("oneshot") and (r["agent"].get("verdict") or {}).get("category")
             == (r["oneshot"].get("verdict") or {}).get("category")]
    calls = rv.get("model_calls", [])
    agent_calls = sum(len(r["agent"].get("model_calls", [])) for r in agent_items)
    tok_in = sum((c.get("tokens") or [0, 0])[0] or 0 for c in calls)
    tok_out = sum((c.get("tokens") or [0, 0])[1] or 0 for c in calls)
    purposes = Counter(c.get("purpose", "other") for r in agent_items for c in r["agent"].get("model_calls", []))
    tools = Counter(t["event"] for r in agent_items for t in r["agent"].get("trace", []))
    approvals = [t for r in agent_items for t in r["agent"].get("trace", []) if t["event"] == "approval"]

    numbers = {
        "subject": {"package": "openminion", "version": "0.1.25", "tag_commit": "19ec40cd"},
        "examples": len(recs),
        "pages": len({r["page"] for r in recs}),
        "ran_as_written": len(recs) - len(failed),
        "failed_as_written": len(failed),
        "by_category": {k: by_cat.get(k, 0) for k in ORDER if by_cat.get(k)},
        "explained_by": dict(by_source),
        "agent": {
            "investigated": len(agent_items),
            "with_verdict": sum(1 for r in agent_items if r["agent"].get("verdict")),
            "fixes_proposed": len(agent_fixes),
            "fixes_verified": sum(1 for r in agent_fixes if _fix_ok(r["agent"])),
            "model_calls": agent_calls,
            "calls_by_pass": dict(purposes),
            "tool_calls": {k: v for k, v in tools.items() if k not in ("approval", "budget", "retry", "invalid_output")},
            "approvals_asked": len(approvals),
            "approvals_granted": sum(1 for a in approvals if a.get("approved")),
            "median_seconds": sorted(r["agent"].get("seconds", 0) for r in agent_items)[len(agent_items) // 2] if agent_items else 0,
        },
        "oneshot": {
            "asked": len(one_items),
            "with_verdict": sum(1 for r in one_items if r["oneshot"].get("verdict")),
            "fixes_proposed": len(one_fixes),
            "fixes_verified": sum(1 for r in one_fixes if _fix_ok(r["oneshot"])),
        },
        "agent_oneshot_same_category": len(agree),
        "tokens": {"input": tok_in, "output": tok_out},
        "model": rv.get("agent_model"),
        "sandbox_model": rv.get("sandbox_model"),
        "review_seconds": round((rv.get("finished") or 0) - (rv.get("started") or 0)),
        "review_finished": rv.get("finished"),
        "docsrun_commit": _git("rev-parse", "--short", "HEAD", cwd=Path(__file__).parent),
    }
    if baseline_path and baseline_path.exists():
        b = json.loads(baseline_path.read_text())["results"]
        numbers["baseline_run"] = {"examples": len(b), "ran": sum(1 for x in b.values() if x["ok"])}
    if labels_path and labels_path.exists():
        labels = json.loads(labels_path.read_text())
        def acc(key):
            hit = tot = 0
            for r in failed:
                lab = labels.get(r["id"])
                v = ((r.get(key) or {}).get("verdict") or {}).get("category") if key in ("agent", "oneshot") else None
                if lab and v:
                    tot += 1
                    hit += v == lab["category"]
            return {"correct": hit, "labelled": tot}
        numbers["accuracy_vs_labels"] = {"agent": acc("agent"), "oneshot": acc("oneshot"), "labels": len(labels)}

    report = []
    for r in recs:
        v = r.get("verdict") or {}
        report.append({"id": r["id"], "page": r["page"], "line": r["line"], "kind": r["kind"],
                       "head": r["code"].strip().splitlines()[0][:110] if r["code"].strip() else "",
                       "ok": r["run"]["ok"], "category": None if r["run"]["ok"] else cat(r), "by": v.get("by"),
                       "fix_verified": _fix_ok(r.get("agent"))})
        (out_dir / "items" / f"{r['id']}.json").write_text(json.dumps(r, indent=1))
    (out_dir / "report.json").write_text(json.dumps({"categories": CATEGORY_NAMES, "items": report}, indent=1))
    (out_dir / "numbers.json").write_text(json.dumps(numbers, indent=1))
    return numbers
