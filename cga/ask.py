"""End to end: question -> plan -> validate -> run -> gates -> reply, with a run card that can be replayed without the LLM.

    python -m cga.ask "How did soil moisture amplify the July 2022 heatwave at Majadas?" \
        --backend claude --archive-dir ARCHIVES --package CLASS_Local_Package --out runs/ask_001

Replay without any LLM:  python -m cga.ask --replay runs/ask_001/run_card.json --archive-dir ... --package ... --out ...
"""
import argparse
import json
from pathlib import Path
import sys

from . import llm, planner, reply
from .executor import commands, run
from .spec import ExperimentSpec
from .tools import Tools
from .validate import validate


def refusal_text(spec):
    what = {"out_of_scope": "This question is outside what the system can answer.",
            "insufficient_data": "I cannot answer this question with the available data."}[spec.status]
    return f"{what} {spec.refusal_reason}"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("question", nargs="?")
    p.add_argument("--backend", choices=["claude", "ollama"], default="claude")
    p.add_argument("--model")
    p.add_argument("--replay", type=Path, help="run card from an earlier run: reuse its spec, no LLM")
    p.add_argument("--archive-dir", type=Path, required=True)
    p.add_argument("--package", type=Path, required=True, help="CLASS package exposing class_core")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--template-reply", action="store_true", help="skip the LLM reply writer (ablation)")
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    tools = Tools(a.archive_dir)
    card = dict(question=a.question)

    if a.replay:
        old = json.loads(a.replay.read_text())
        spec = ExperimentSpec.from_dict(old["spec"])
        card.update(question=spec.question, replayed_from=str(a.replay), planner=dict(status="replayed"))
        errors, resolution = validate(spec, tools)
        if errors:
            sys.exit(f"Replayed spec no longer validates: {errors}")
        b = None
    else:
        if not a.question:
            p.error("question required unless --replay")
        b = llm.backend(a.backend, **({"model": a.model} if a.model else {}))
        res = planner.plan(a.question, b, tools)
        card["planner"] = {k: res[k] for k in ("status", "errors", "attempts", "transcript", "backend", "prompt")}
        if res["status"] != "accepted":
            card["answer"] = ("I could not turn this question into a valid experiment, so no answer is given. "
                              "Validator errors: " + "; ".join(res["errors"]))
            return _finish(a.out, card)
        spec, resolution = res["spec"], res["resolution"]
    card.update(spec=spec.to_dict(), resolution=resolution)

    if spec.status != "plan":
        card["answer"] = refusal_text(spec)
        return _finish(a.out, card)
    cmds = commands(spec, resolution, a.package, tools.archive(resolution["site"]), a.out,
                    python=sys.executable, archive_dir=a.archive_dir)
    if spec.paired_site and not any("paired_towers.py" in c[1] for c in cmds):
        card["paired_diagnostic"] = f"not run: an archive for {spec.paired_site} or ES-LM2 was not found in {a.archive_dir}"
    card["commands"] = cmds
    run(cmds)
    report = json.loads((a.out / "score" / "gate_report.json").read_text())
    card["decision"] = report["decision"]
    if a.template_reply or b is None:
        card["answer"] = (a.out / "score" / "answer.txt").read_text().strip()
        card["reply"] = dict(source="template")
    else:
        r = reply.write(report, b)
        card["answer"], card["reply"] = r["text"], {k: r[k] for k in ("source", "attempts", "backend", "prompt")}
    return _finish(a.out, card)


def _finish(out, card):
    (out / "run_card.json").write_text(json.dumps(card, indent=1, default=str))
    (out / "answer.txt").write_text(card["answer"] + "\n")
    print(card["answer"])
    return card


if __name__ == "__main__":
    main()
