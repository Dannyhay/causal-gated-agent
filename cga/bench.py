"""Planner benchmark over benchmark/questions.yaml (planner-level questions only).

    python -m cga.bench --backend claude --archive-dir ARCHIVES --out results/bench_claude.json [--repeats 3]

Expected behaviour comes only from the frozen labels in questions.yaml:
  match_reference_spec  -> accepted "plan", graded field by field against reference_spec_structured.yaml
  refuse_missing_data, refuse_short_reference, refuse_wrong_year -> "insufficient_data"
  refuse_scope          -> "out_of_scope"
  real_unlabelled       -> reported, not scored
D* and A4 are scorer fixtures (gate faults), not planner questions, and are skipped here.
Metrics: first-attempt validity, attempts, status agreement, reference-spec agreement, run-to-run agreement.
"""
import argparse
import json
from pathlib import Path

import yaml

from . import llm, planner
from .grade import grade
from .spec import ExperimentSpec
from .tools import ROOT, Tools

EXPECT = {"match_reference_spec": "plan", "refuse_missing_data": "insufficient_data",
          "refuse_short_reference": "insufficient_data", "refuse_wrong_year": "insufficient_data",
          "refuse_scope": "out_of_scope"}


def run(backend, tools, repeats=1):
    qs = yaml.safe_load((ROOT / "benchmark/questions.yaml").read_text())
    ref = ExperimentSpec.from_dict(yaml.safe_load((ROOT / "benchmark/reference_spec_structured.yaml").read_text()))
    rows = []
    for qid, text, label in qs:
        if qid.startswith("D") or qid == "A4":
            continue
        for k in range(repeats):
            r = planner.plan(text, backend, tools)
            spec = r["spec"]
            row = dict(id=qid, repeat=k, label=label, planner_status=r["status"], attempts=len(r["attempts"]),
                       first_attempt_valid=bool(r["attempts"]) and not r["attempts"][0]["errors"],
                       spec_status=spec.status if spec else None, spec=spec.to_dict() if spec else None)
            if label in EXPECT:
                row["status_correct"] = row["spec_status"] == EXPECT[label]
            if label == "match_reference_spec" and spec:
                row["grade"] = grade(spec, ref)
            rows.append(row)
    scored = [r for r in rows if "status_correct" in r]
    summary = dict(backend=backend.describe(), prompt=planner.prompt_version(), n_runs=len(rows),
                   first_attempt_validity=sum(r["first_attempt_valid"] for r in rows) / len(rows),
                   mean_attempts=sum(r["attempts"] for r in rows) / len(rows),
                   status_accuracy=sum(r["status_correct"] for r in scored) / len(scored) if scored else None,
                   n_status_scored=len(scored),
                   reference_fraction_matched=[r["grade"]["fraction_matched"] for r in rows if "grade" in r])
    if repeats > 1:
        agree = []
        for qid in {r["id"] for r in rows}:
            specs = [json.dumps(r["spec"], sort_keys=True) for r in rows if r["id"] == qid]
            agree.append(len(set(specs)) == 1)
        summary["run_to_run_identical_specs"] = sum(agree) / len(agree)
    return dict(summary=summary, rows=rows)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--backend", choices=["claude", "ollama"], default="claude")
    p.add_argument("--model")
    p.add_argument("--archive-dir", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--repeats", type=int, default=1)
    a = p.parse_args(argv)
    b = llm.backend(a.backend, **({"model": a.model} if a.model else {}))
    res = run(b, Tools(a.archive_dir), a.repeats)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res["summary"], indent=1))


if __name__ == "__main__":
    main()
