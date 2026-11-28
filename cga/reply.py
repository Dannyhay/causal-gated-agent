"""Reply writer with slot-filling: the LLM writes {{path|format}} placeholders; code fills every number.

Checks before a reply is accepted (each failure goes back to the LLM, max 3 attempts, then the template):
  1. every placeholder resolves to a number in the gate report, with a valid format;
  2. no bare digits outside placeholders (dates, clock times and names such as G5 or ERA5 are labels);
  3. decision consistency: for refuse/withhold, the first sentence says no reliable answer is given, every
     sentence that uses a withheld_effect value calls it withheld, and each failed gate is named;
  4. at most 200 words.
The rendered text then passes score_gates.grounded() as a final, independent check.
"""
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import score_gates  # noqa: E402

PROMPT = ROOT / "prompts/reply_v1.md"
SLOT = re.compile(r"\{\{\s*([\w.\-]+)\s*\|\s*([^}]*?)\s*\}\}")
LABELS = re.compile(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}|\b[A-Za-z][A-Za-z-]*\d\w*|15 m|10-30 cm|95 %|W m-2")
NO_ANSWER = ("cannot", "can't", "not able", "no reliable", "not releasing", "not give", "withhold", "refuse")
WORD_NUMBERS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
                "eleven", "twelve", "dozen", "twenty", "thirty", "forty", "fifty", "hundred")
MAX_ATTEMPTS = 3


GATE_NAMES = dict(G1="model energy-balance closure", G2="model soil-water budget", G3="physical bounds",
                  G4="observed temperature skill at the tower height", G5="observed turbulent-flux skill (H and LE)",
                  G6="counterfactual soil-moisture contrast against the reference years",
                  G7="causal consistency of the soil-temperature response (information flow)",
                  G8="robustness across soil-parameter scenarios")


def view(report):
    """Compact subset of the report shown to the LLM (same paths as the full report)."""
    g = report["gates"]
    flux = lambda d: {k: d[k] for k in ("n", "mean_model", "mean_obs", "bias", "relative_bias", "correlation", "verdict") if k in d}
    v = dict(decision=report["decision"], gate_names=GATE_NAMES,
             failed_gates=report["failed_gates"], pending_gates=report["pending_gates"],
             event_days=report["event_days"], excluded_days=report["excluded_days"],
             gates=dict(G4={k: g["G4"][k] for k in ("n", "bias_K", "rmse_K", "verdict")},
                        G5=dict(verdict=g["G5"]["verdict"],
                                measured=dict(H=flux(g["G5"]["measured"]["H"]), LE=flux(g["G5"]["measured"]["LE"])),
                                bowen_closed=dict(H=flux(g["G5"]["bowen_closed"]["H"]), LE=flux(g["G5"]["bowen_closed"]["LE"])))),
             withheld_effect={k: report["withheld_effect"][k] for k in ("mean_dT15_K", "min_day", "max_day", "sweep_min", "sweep_max")})
    if "summary" in g.get("G6", {}):
        v["gates"]["G6"] = dict(verdict=g["G6"]["verdict"], summary=g["G6"]["summary"])
    return v


def lookup(report, path):
    x = report
    for part in path.split("."):
        if isinstance(x, dict) and part in x:
            x = x[part]
        else:
            raise KeyError(path)
    return x


def check_and_render(text, report):
    errors, out = [], []
    pos = 0
    for m in SLOT.finditer(text):
        out.append(text[pos:m.start()])
        pos = m.end()
        path, fmt = m.group(1), m.group(2)
        if fmt in ("%", "f", ""):          # bare specs print six decimals; round sensibly instead
            fmt = ".0%" if fmt == "%" else ".2f"
        try:
            val = lookup(report, path)
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise TypeError
            out.append(format(val, fmt))
        except KeyError:
            errors.append(f"placeholder path not in report: {path}")
        except (TypeError, ValueError):
            errors.append(f"placeholder is not a number or has a bad format: {{{{{path}|{fmt}}}}}")
    out.append(text[pos:])
    prose_only = LABELS.sub(" ", SLOT.sub(" ", text))
    bare = re.findall(r"\d+(?:\.\d+)?", prose_only)
    if bare:
        errors.append(f"bare numbers typed outside placeholders: {sorted(set(bare))}")
    # A quantity spelled as a word is still a quantity, and is not checked against the report.
    spelled = [w for w in WORD_NUMBERS if re.search(rf"\b{w}s?\b", prose_only, re.I)]
    if spelled:
        errors.append(f"quantities written as words, which cannot be checked against the report: {spelled}; "
                      f"use a placeholder or rephrase without the count")
    decision = report["decision"]
    sentences = [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]
    if decision != "answer":
        if not sentences or not any(w in sentences[0].lower() for w in NO_ANSWER):
            errors.append(f"decision is {decision!r}: the first sentence must say that no reliable answer is given")
        for s in sentences:
            if "withheld_effect." in s and "withheld" not in SLOT.sub(" ", s).lower():
                errors.append("a sentence uses a withheld_effect value without calling it withheld")
        prose = SLOT.sub(" ", text)
        for gname in report["failed_gates"]:
            if not re.search(rf"\b{gname}\b", prose):
                errors.append(f"failed gate {gname} is not named")
    if len(SLOT.sub("N", text).split()) > 200:
        errors.append("longer than 200 words")
    rendered = "".join(out)
    if not errors:
        try:
            score_gates.grounded(rendered, report)
        except ValueError as e:
            errors.append(str(e))
    return errors, rendered


def write(report, backend):
    """Returns dict(text, source='llm'|'template', attempts, backend, prompt)."""
    tool = dict(name="submit_reply", description="Submit the reply text with {{path|format}} placeholders for every number.",
                input_schema={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})
    system = PROMPT.read_text()
    turns = [{"role": "user", "text": "Gate report:\n" + json.dumps(view(report), indent=1)}]
    attempts = []
    for _ in range(MAX_ATTEMPTS + 2):
        r = backend.chat(system, turns, [tool])
        turns.append({"role": "assistant", "text": r["text"], "tool_calls": r["tool_calls"]})
        sub = [c for c in r["tool_calls"] if c["name"] == "submit_reply"]
        if not sub:
            turns.append({"role": "user", "text": "Call submit_reply with the reply text."})
            continue
        raw = sub[0]["input"].get("text", "")
        errors, rendered = check_and_render(raw, report)
        attempts.append(dict(raw=raw, errors=errors))
        if not errors:
            return dict(text=rendered, source="llm", attempts=attempts, backend=backend.describe(), prompt=_ver())
        if len(attempts) >= MAX_ATTEMPTS:
            break
        turns.append({"role": "tool", "results": [dict(id=sub[0]["id"], name="submit_reply",
                                                       content=json.dumps(dict(result="rejected", errors=errors)))]})
    text = score_gates.grounded(score_gates.explain(report), report)
    return dict(text=text, source="template", attempts=attempts, backend=backend.describe(), prompt=_ver())


def _ver():
    return dict(file=PROMPT.name, sha256=hashlib.sha256(PROMPT.read_bytes()).hexdigest())
