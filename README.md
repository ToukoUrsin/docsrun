# docsrun

Runs every code example in the OpenMinion 0.1.25 docs exactly as written, has an OpenMinion agent explain each failure, and counts a fix only after it runs.

**Live:** https://hk-2418.fly.dev (open any failing example and press *Run this example live*)

## The numbers

<!-- numbers:start -->
<!-- numbers:end -->

Every number above and on the site comes from one file, `web/data/numbers.json`, written by `docsrun publish` from the recorded review (`web/data/items/*.json` holds each example's run, verdict, agent steps and request ids).

## How it works

1. **Extract** (`docsrun/extract.py`): fenced Python blocks, shell lines that start with `openminion` or run an example script, and runnable scripts under `examples/`. `export`/`cd` lines become the page's preamble.
2. **Run as written** (`docsrun/sandbox.py`, `baseline.py`): one fresh sandbox per page (temporary HOME, copy of the docs tree as working directory, openminion 0.1.25, a provider configured with `openminion setup --provider cortensor-portal` unless the page sets one up itself). Examples on a page run in order. No edits, no retries.
3. **Explain** (`triage.py`, `investigate.py`): rules take the obvious failures (placeholders, missing credentials, servers that keep serving, snippets that use names they never define). The rest go to an OpenMinion agent.
4. **Prove**: when the agent says the docs are wrong it must give corrected code; docsrun runs it in the same sandbox. Only a passing re-run counts.
5. **Compare** (`oneshot.py`): the same facts go to one model call with no tools. Its fixes are run the same way.

### The OpenMinion SDK workflow

```python
with Agent(instructions=INSTRUCTIONS,                 # short: 0.1.25 cuts long instructions (see findings)
           tools=[get_case, read_docs, cli_help, search_source, run_candidate],
           forced_tools=["get_case"],                 # the case facts arrive as the first tool result
           output_type=Verdict,                       # Pydantic: category, explanation, evidence, fixed_code
           config_path=cfg, session_id=f"docsrun-{item.id}") as agent:
    res = agent.run(ASK, timeout_seconds=240, approval_callback=inv.approve)
```

- `get_case`, `read_docs`, `cli_help`, `search_source` are `@tool(min_scope="READ_ONLY", idempotent=True)`: they run without asking.
- `run_candidate` is a write tool: OpenMinion asks `approval_callback` before every call; docsrun approves sandbox runs only and records each decision.
- `agents.json` turns off memory, reflection and fact extraction for these one-shot investigations and raises the token budget (`docsrun/agent_home.py`).
- Model calls go through `docsrun/pacer.py`: under the relay's rate limit, 429s retried, every request id recorded. Sandbox code gets a local URL and a dummy key; the pacer adds the real key.

### The site

`docsrun/web.py` (standard library only) serves `web/`: a static page, the recorded run, and one live run at a time (`POST /api/run/<example id>`), which repeats steps 2 to 4 for one example on the server.

## Reproduce

```bash
git clone https://github.com/ToukoUrsin/docsrun && cd docsrun
python3.12 -m venv .venv && .venv/bin/pip install openminion==0.1.25
git clone --depth 1 --branch v0.1.25 https://github.com/openminion/openminion corpus
export DOCSRUN_MODEL_BASE_URL=https://api.openai.com/v1 DOCSRUN_MODEL_API_KEY=sk-... DOCSRUN_MODEL=gpt-4.1-mini
.venv/bin/python -m docsrun.cli extract corpus --out items.json
.venv/bin/python -m docsrun.cli baseline corpus --items items.json --out baseline.json   # run as written only
.venv/bin/python -m docsrun.cli review corpus --items items.json --out review.json       # + rules, agent, one-call baseline
.venv/bin/python -m docsrun.cli publish review.json --baseline baseline.json --out web/data
PORT=8080 DOCSRUN_CORPUS=corpus DOCSRUN_VENV_BIN=.venv/bin .venv/bin/python -m docsrun.web
```

Any OpenAI-compatible endpoint can be set, Cortensor Portal included (`DOCSRUN_AGENT_MODEL_BASE_URL=https://api.cortensor.app/v1`, `DOCSRUN_AGENT_MODEL=gemma4`, `DOCSRUN_AGENT_MODEL_API_KEY=$CORTENSOR_API_KEY` sends only the agent there). On 2026-12-03 Portal was too slow for the agent's turns; see FINDINGS.md. Unit tests, no network: `python -m unittest discover -s tests`. Repros for the findings: `repro/`.

## Findings about OpenMinion

Full write-up with steps, expected and actual results: [FINDINGS.md](FINDINGS.md) and the site's Findings page.

## Real, synthetic, simulated

- Real: every run, verdict, fix and request id in `web/data` comes from one recorded review of the unmodified OpenMinion 0.1.25 docs (tag `19ec40cd`). Live runs on the site are real runs on the server.
- Model: the recorded review and the live site use gpt-6-luna through a capped OpenAI-compatible relay. The Cortensor Portal measurements in FINDINGS.md are separate real runs, with request ids.
- Nothing is simulated. The one mock in the repo (`repro/instructions_cut.py`) is a local stand-in model used only to show what OpenMinion sends.
- The verdict accuracy line compares against labels the author assigned by hand (`labels.json`).

## Limits

- The sandbox is a temporary directory with resource limits, not a container. Fine for a project's own docs; do not point it at untrusted ones.
- Verdict categories are a model's judgement; the proven-fix count is not, because each fix was run.
- Live runs take one example on its own, so an example that depends on an earlier step can fail live and pass in the recorded page run.
- The live site allows one run at a time and a daily ceiling, because model calls are capped.

Built by Touko Ursin with AI agents (Claude). MIT licence.
