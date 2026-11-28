# The agent layer (`cga/`)

```
question --planner (LLM, tools)--> ExperimentSpec --validator (code)--> eligible days
  --executor (code)--> CLASS4GL runs --gates (code)--> answer / withhold / refuse
  --reply writer (LLM, slot-filling)--> reply, checked by code --> run_card.json
```

| Module | Role | LLM? |
|---|---|---|
| `cga/spec.py` | ExperimentSpec + JSON Schema | no |
| `cga/tools.py` | sites, sourced regional events (`configs/events.yaml`), tower heat-run audit, per-day eligibility | no |
| `cga/validate.py` | rejects invalid or protocol-breaking specs; resolves eligible days and exclusions | no |
| `cga/executor.py` | spec → `pilot_pair.py`, `score_g6.py`, `score_gates.py` | no |
| `cga/planner.py` | tool-calling loop; finishes with `submit_spec`; validator errors fed back, ≤ 3 attempts | yes |
| `cga/reply.py` | the LLM writes `{{path\|format}}` placeholders; code fills numbers and checks paths, bare digits, decision consistency and named failed gates; ≤ 3 attempts, then the template | yes |
| `cga/llm.py` | `Claude` (Messages API; `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`), `Ollama` (local `/api/chat`), `Mock` (scripted, tests) | — |
| `cga/ask.py` | end to end, writes `run_card.json`; `--replay` reruns a card's spec with no LLM | — |
| `cga/bench.py` | planner benchmark over `benchmark/questions.yaml` | — |

Prompts are versioned in `prompts/`; their SHA-256 is recorded in every run card.

## Run

Credentials for the hosted backend, either way (an API key wins if both are set):

```bash
export ANTHROPIC_API_KEY=sk-ant-...                                      # Console API key
ant auth login && export ANTHROPIC_AUTH_TOKEN=$(ant auth print-credentials --access-token)   # or OAuth, short-lived
```

```bash
python -m cga.ask "How did soil moisture amplify the July 2022 heatwave at Majadas?" \
  --backend claude --archive-dir ~/Documents/Codex/2026-08-29/do/outputs/fluxnet-2025/archives \
  --package ~/Documents/Work_Station/CLASS4GL/CLASS_Local_Package --out runs/ask_001

ollama pull qwen3:8b                                   # open-weight backend (CGA_OLLAMA_MODEL to change)
python -m cga.ask "..." --backend ollama ...

python -m cga.ask --replay runs/ask_001/run_card.json --archive-dir ... --package ... --out runs/ask_001_replay
python -m cga.bench --backend claude --archive-dir ... --out results/bench_claude.json --repeats 3
python -m unittest discover tests                      # CGA_ARCHIVE_DIR=... adds the real-archive tests
```

Model IDs: `CGA_CLAUDE_MODEL` (default `claude-sonnet-5-5`), `CGA_OLLAMA_MODEL` (default `qwen3:8b`).

`temperature` is not sent to the hosted backend: current models deprecate the field and reject the request. Sampling variation is therefore measured rather than suppressed — use `cga.bench --repeats 3` and read `run_to_run_identical_specs`. The local backend still runs at temperature 0.

Check the connection before a run: `python -m cga.llm [--backend ollama] [--model ID]` makes a plain call and a call carrying the planner's tools, and prints the API's own error if either fails.

## Status

Tested with scripted (mock) responses only: planner success, validator-driven retry, failure after three attempts, out-of-scope and insufficient-data refusals, every reply check, the template fallback, and both live message formats. No live Claude or Ollama call has been made yet. End to end with a scripted backend on the real ES-LM2 data, the run reproduces the 13–17 July refusal, and `--replay` reaches the same spec and decision without an LLM.
