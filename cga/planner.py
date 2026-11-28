"""Planner loop: question -> validated ExperimentSpec, via tool calls. The validator, not the LLM, decides validity."""
import hashlib
import json
from pathlib import Path

from .spec import ExperimentSpec, json_schema
from .tools import TOOL_SCHEMAS, Tools
from .validate import validate

PROMPT = Path(__file__).resolve().parents[1] / "prompts/planner_v1.md"
MAX_ATTEMPTS = 3          # first submission + 2 retries (plan section 4)
MAX_TURNS = 14


def prompt_version():
    text = PROMPT.read_text()
    return dict(file=PROMPT.name, sha256=hashlib.sha256(text.encode()).hexdigest())


def _tools():
    submit = dict(name="submit_spec", description="Submit the experiment specification. Returns 'accepted' or a list of errors.",
                  input_schema=json_schema())
    return TOOL_SCHEMAS + [submit]


def _call(tools: Tools, name, args):
    fn = {"list_sites": tools.list_sites, "site_info": tools.site_info, "regional_events": tools.regional_events,
          "detect_event": tools.detect_event, "check_eligibility": tools.check_eligibility}[name]
    try:
        return fn(**args)
    except TypeError as e:
        return dict(error=f"bad arguments: {e}")


def plan(question, backend, tools: Tools):
    """Returns dict(status, spec, resolution, errors, attempts, transcript, backend, prompt)."""
    system = PROMPT.read_text()
    turns = [{"role": "user", "text": question}]
    attempts, transcript = [], []
    for _ in range(MAX_TURNS):
        r = backend.chat(system, turns, _tools())
        turns.append({"role": "assistant", "text": r["text"], "tool_calls": r["tool_calls"]})
        transcript.append(dict(assistant=r["text"], tool_calls=r["tool_calls"], usage=r.get("raw_usage")))
        if not r["tool_calls"]:
            turns.append({"role": "user", "text": "Call submit_spec to finish."})
            continue
        results = []
        for c in r["tool_calls"]:
            if c["name"] != "submit_spec":
                out = _call(tools, c["name"], c["input"])
            else:
                try:
                    spec = ExperimentSpec.from_dict(dict(c["input"], question=question))
                    errors, resolution = validate(spec, tools)
                except (ValueError, TypeError) as e:
                    spec, errors, resolution = None, [f"schema: {e}"], None
                attempts.append(dict(spec=c["input"], errors=errors))
                if not errors:
                    out = dict(result="accepted")
                    transcript[-1]["tool_results"] = results + [dict(name=c["name"], content=out)]
                    return dict(status="accepted", spec=spec, resolution=resolution, errors=[], attempts=attempts,
                                transcript=transcript, backend=backend.describe(), prompt=prompt_version())
                if len(attempts) >= MAX_ATTEMPTS:
                    return dict(status="planner_failed", spec=None, resolution=None, errors=errors, attempts=attempts,
                                transcript=transcript, backend=backend.describe(), prompt=prompt_version())
                out = dict(result="rejected", errors=errors, attempts_left=MAX_ATTEMPTS - len(attempts))
            results.append(dict(id=c["id"], name=c["name"], content=json.dumps(out, default=str)))
        transcript[-1]["tool_results"] = [dict(name=x["name"], content=json.loads(x["content"])) for x in results]
        turns.append({"role": "tool", "results": results})
    return dict(status="planner_failed", spec=None, resolution=None, errors=["turn limit reached"], attempts=attempts,
                transcript=transcript, backend=backend.describe(), prompt=prompt_version())
