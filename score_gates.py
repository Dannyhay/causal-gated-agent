"""Score the frozen skill gates (G4, G5) for a pilot run and decide: release the effect, or refuse.

    python score_gates.py RUN_DIR [RUN_DIR ...] --archive TOWER_ARCHIVE [--g6 G6.json] [--exclude DAY=reason] [--out DIR]

Reads RUN_DIR/run_card.json and RUN_DIR/baseline_control_afternoon.csv (control member at the
preregistered soil parameters, matched afternoon half-hours, UTC) and the tower archive for the
closure correction. Writes RUN_DIR/gate_report.json and RUN_DIR/answer.txt. Never edits run_card.json.

Thresholds come only from configs/gates.yaml (frozen in protocol-v1):
  G4: |mean bias| <= absolute_bias_max_K and RMSE <= temperature_rmse_max_K (15 m operator vs TA).
  G5: for H and LE separately, on slots with a measured (QC 0) observation:
      correlation >= min_flux_correlation_each, |mean(model-obs)| / |mean(obs)| <= max_abs_relative_bias_each,
      and |mean(obs)| >= min_abs_observed_mean_W_m2 (else inconclusive for that flux).
      closure_sensitivity "require same skill verdict": scored twice, on measured fluxes and on
      Bowen-ratio-closed fluxes (H, LE scaled by (Rn - G)/(H + LE) per half-hour). Different verdicts
      -> inconclusive.
Gates not computed here (G2, G3, G6, G7, G8) are reported as "not_evaluated". Release requires every
mandatory gate to pass, so a run with any not_evaluated gate can at best be "withheld", never "answered".
Every number in answer.txt is taken from gate_report.json (checked before writing).
"""
import argparse
import json
from pathlib import Path
import re
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
MANDATORY = ["G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8"]


def gates_config():
    """Minimal reader for the flow-style mappings in configs/gates.yaml (no YAML dependency)."""
    text = (ROOT / "configs/gates.yaml").read_text()
    out = {}
    for key in ["G4", "G5"]:
        m = re.search(rf"^{key}:\s*\{{(.*)\}}\s*$", text, re.M)
        if not m:
            raise ValueError(f"{key} not found in gates.yaml")
        fields = {}
        for part in re.split(r",\s*(?=[A-Za-z0-9_]+:)", m.group(1)):
            k, v = part.split(":", 1)
            v = v.strip()
            try:
                fields[k.strip()] = float(v)
            except ValueError:
                fields[k.strip()] = v
        out[key] = fields
    return out


def closure_terms(archive, index_utc):
    """Tower NETRAD and measured G at the given UTC half-hours (archive clock is UTC+1)."""
    with ZipFile(archive) as z:
        name, = [n for n in z.namelist() if "_ES-LM2_FLUXNET_FLUXMET_HH_" in n]
        with z.open(name) as f:
            header = pd.read_csv(f, nrows=0).columns
        cols = ["TIMESTAMP_START", "NETRAD", "G_F_MDS"] + (["G_F_MDS_QC"] if "G_F_MDS_QC" in header else []) \
            + [c for c in ["H_CORR", "LE_CORR"] if c in header]
        with z.open(name) as f:
            x = pd.read_csv(f, usecols=cols, na_values=-9999)
    x.index = pd.to_datetime(x.TIMESTAMP_START.astype(str), format="%Y%m%d%H%M") - pd.Timedelta(hours=1)
    if "G_F_MDS_QC" in x:
        x["G_F_MDS"] = x.G_F_MDS.where(x.G_F_MDS_QC.eq(0))
    return x.reindex(index_utc)[[c for c in ["NETRAD", "G_F_MDS", "H_CORR", "LE_CORR"] if c in x]]


def flux_scores(model, obs, cfg):
    ok = obs.notna() & model.notna()
    m, o = model[ok], obs[ok]
    n = int(ok.sum())
    if n < 3:
        return dict(n=n, verdict="inconclusive", reason="fewer than 3 matched half-hours")
    mean_obs = float(o.mean())
    bias = float((m - o).mean())
    rel = bias / mean_obs if mean_obs != 0 else np.inf
    r = float(np.corrcoef(m, o)[0, 1]) if o.std() > 0 and m.std() > 0 else float("nan")
    res = dict(n=n, mean_model=float(m.mean()), mean_obs=mean_obs, bias=bias, relative_bias=float(rel), correlation=r)
    if abs(mean_obs) < cfg["min_abs_observed_mean_W_m2"]:
        res.update(verdict="inconclusive", reason="observed mean below the minimum")
        return res
    fails = []
    if not (r >= cfg["min_flux_correlation_each"]):
        fails.append("correlation")
    if abs(rel) > cfg["max_abs_relative_bias_each"]:
        fails.append("relative_bias")
    res.update(verdict="fail" if fails else "pass", failed=fails)
    return res


def combine(verdicts):
    if "fail" in verdicts:
        return "fail"
    if "inconclusive" in verdicts:
        return "inconclusive"
    return "pass"


def load(run_dirs):
    cards, frames = [], []
    for d in run_dirs:
        card = json.loads((d / "run_card.json").read_text())
        f = pd.read_csv(d / "baseline_control_afternoon.csv", index_col=0, parse_dates=True)
        f["day"] = card.get("event_day", str(f.index[0].date()))
        cards.append(card)
        frames.append(f)
    return cards, pd.concat(frames).sort_index()


def score(run_dirs, archive, g6=None, excluded=None):
    cfg = gates_config()
    cards, a = load(run_dirs)

    # G4: 15 m model temperature vs measured TA
    t = a[["model_T15_K", "TA_F_MDS"]].dropna()
    err = t.model_T15_K - (t.TA_F_MDS + 273.15)
    g4 = dict(n=len(t), bias_K=float(err.mean()), rmse_K=float(np.sqrt((err ** 2).mean())),
              thresholds=dict(bias=cfg["G4"]["absolute_bias_max_K"], rmse=cfg["G4"]["temperature_rmse_max_K"]))
    g4["verdict"] = ("inconclusive" if len(t) < 3 else
                     "pass" if abs(g4["bias_K"]) <= g4["thresholds"]["bias"] and g4["rmse_K"] <= g4["thresholds"]["rmse"]
                     else "fail")

    # G5: measured and closure-corrected fluxes
    closure = closure_terms(archive, a.index)
    avail = closure.NETRAD - closure.G_F_MDS
    turb = a.H_F_MDS + a.LE_F_MDS
    factor = (avail / turb).where((turb > 50) & (avail > 0))
    variants = {"measured": (a.H_F_MDS, a.LE_F_MDS),
                "bowen_closed": (a.H_F_MDS * factor, a.LE_F_MDS * factor)}
    g5 = {"thresholds": {k: cfg["G5"][k] for k in ["min_flux_correlation_each", "max_abs_relative_bias_each",
                                                    "min_abs_observed_mean_W_m2"]}}
    for label, (h, le) in variants.items():
        hs, ls = flux_scores(a.model_H, h, cfg["G5"]), flux_scores(a.model_LE, le, cfg["G5"])
        g5[label] = dict(H=hs, LE=ls, verdict=combine([hs["verdict"], ls["verdict"]]))
    if {"H_CORR", "LE_CORR"} <= set(closure):
        # Diagnostic only (not part of the frozen verdict): FLUXNET's own closure-corrected fluxes.
        ok = a.LE_F_MDS.notna()
        g5["diagnostic_fluxnet_corr"] = dict(H=flux_scores(a.model_H, closure.H_CORR.where(ok), cfg["G5"]),
                                             LE=flux_scores(a.model_LE, closure.LE_CORR.where(ok), cfg["G5"]))
    g5["closure_factor"] = dict(n=int(factor.notna().sum()),
                                median=float(factor.median()) if factor.notna().any() else None)
    vm, vb = g5["measured"]["verdict"], g5["bowen_closed"]["verdict"]
    if g5["closure_factor"]["n"] < 3:
        g5["verdict"], g5["note"] = "inconclusive", "closure correction unavailable on enough half-hours"
    elif vm == vb:
        g5["verdict"] = vm
    else:
        g5["verdict"], g5["note"] = "inconclusive", "measured and closure-corrected verdicts differ"

    per_day = {}
    for day, f in a.groupby("day"):
        tt = f[["model_T15_K", "TA_F_MDS"]].dropna()
        e = tt.model_T15_K - (tt.TA_F_MDS + 273.15)
        le = f[["model_LE", "LE_F_MDS"]].dropna()
        hh = f[["model_H", "H_F_MDS"]].dropna()
        per_day[day] = dict(T_bias_K=float(e.mean()), T_rmse_K=float(np.sqrt((e ** 2).mean())),
                            H_model=float(hh.model_H.mean()), H_obs=float(hh.H_F_MDS.mean()),
                            LE_model=float(le.model_LE.mean()), LE_obs=float(le.LE_F_MDS.mean()), n_LE=len(le))
    gates = {g: dict(verdict="not_evaluated") for g in MANDATORY}
    if g6 is not None:
        resolved = [d for d in g6["days"] if d.get("resolved")]
        g6 = dict(g6, summary=dict(mornings_resolved=len(resolved),
                                   w2_outside_reference_interval=sum("w2" in d.get("layers_outside_reference_interval", [])
                                                                     for d in resolved)))
        gates["G6"] = g6
    gates["G1"] = dict(verdict="pass", note="energy closure asserted inside every simulated member (< 1e-5 W m-2)")
    gates["G4"], gates["G5"] = g4, g5
    failed = [g for g, v in gates.items() if v["verdict"] == "fail"]
    pending = [g for g, v in gates.items() if v["verdict"] in ("not_evaluated", "inconclusive")]
    decision = "refuse" if failed else ("withhold" if pending else "answer")
    effects = {c.get("event_day", "2022-07-13"): dict(
        dT15_K=c["preregistered_baseline"]["exploratory_paired_metrics"]["full"]["T15_K"]["control_minus_reference"],
        sweep_min=c["sweep"]["sign_and_range"]["full"]["dT15_K"]["min"],
        sweep_max=c["sweep"]["sign_and_range"]["full"]["dT15_K"]["max"]) for c in cards}
    vals = [v["dT15_K"] for v in effects.values()]
    report = dict(run_status=sorted({c["status"] for c in cards}), event_days=sorted(effects), excluded_days=excluded or {},
                  decision=decision, failed_gates=failed, pending_gates=pending, gates=gates, per_day=per_day,
                  withheld_effect=dict(per_day=effects, mean_dT15_K=float(np.mean(vals)),
                                       min_day=float(min(vals)), max_day=float(max(vals)),
                                       sweep_min=float(min(v["sweep_min"] for v in effects.values())),
                                       sweep_max=float(max(v["sweep_max"] for v in effects.values()))),
                  thresholds_source="configs/gates.yaml (protocol-v1)")
    return report


def explain(report):
    g4, g5, g6 = report["gates"]["G4"], report["gates"]["G5"], report["gates"]["G6"]
    m = g5["measured"]
    f = lambda x, d=0: f"{x:.{d}f}"
    days = ", ".join(report["event_days"])
    lines = []
    if report["decision"] == "refuse":
        lines.append(f"I cannot give a reliable answer for ES-LM2 on the event afternoons {days}.")
    elif report["decision"] == "withhold":
        lines.append(f"I am not releasing an answer for {days}: some required checks have not been run.")
    else:
        lines.append(f"All required checks passed for {days}.")
    for day, why in report["excluded_days"].items():
        lines.append(f"{day} was not simulated: {why}.")
    lines.append(f"The model reproduces the observed afternoon air temperature at 15 m (bias {f(g4['bias_K'],2)} K, "
                 f"RMSE {f(g4['rmse_K'],2)} K over {g4['n']} half-hours), so the temperature check (G4) "
                 + {"pass": "passes.", "fail": "fails.", "inconclusive": "is inconclusive."}[g4["verdict"]])
    if g5["verdict"] == "fail":
        h, le = m["H"], m["LE"]
        lines.append(f"But it splits the surface energy wrongly. Over the same afternoons sensible heat is {f(h['mean_model'])} W m-2 "
                     f"against {f(h['mean_obs'])} W m-2 measured ({f(100*h['relative_bias'])} %), and evaporation is "
                     f"{f(le['mean_model'])} W m-2 against {f(le['mean_obs'])} W m-2 ({f(100*le['relative_bias'])} %, "
                     f"correlation {f(le['correlation'],2)}, {le['n']} half-hours). The flux check (G5) fails with measured fluxes "
                     f"and with fluxes corrected for the tower's energy-balance gap.")
        lines.append("A model that gets temperature right with the wrong partition can give the wrong answer to a "
                     "soil-moisture question, so its estimate is withheld.")
    if g6.get("verdict") == "inconclusive" and g6.get("days"):
        sm = g6["summary"]
        lines.append(f"The soil-moisture contrast (G6) is inconclusive. On {sm['w2_outside_reference_interval']} of "
                     f"{sm['mornings_resolved']} event mornings the "
                     f"10-30 cm layer was drier than the 95 % interval of the reference years, but the probes' "
                     f"same-probe repeatability is not documented.")
    eff = report["withheld_effect"]
    lines.append(f"Withheld model estimate (not an answer): {f(eff['mean_dT15_K'],2)} K warmer afternoons on average "
                 f"({f(eff['min_day'],2)} to {f(eff['max_day'],2)} K across days, {f(eff['sweep_min'],2)} to "
                 f"{f(eff['sweep_max'],2)} K across the soil-parameter sweep).")
    if report["pending_gates"]:
        lines.append("Not yet passed or evaluated: " + ", ".join(report["pending_gates"]) + ".")
    return "\n".join(lines)


def grounded(text, report):
    """Every number in the text must appear (to its printed precision) somewhere in the report."""
    values = []
    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x):
            values.extend([x, 100 * x])
    walk(report)
    # Labels, not results: gate names, the site, the event date, the sensor height and units.
    scrubbed = re.sub(r"\d{4}-\d{2}-\d{2}|\d{2}:\d{2}|\b[A-Za-z][A-Za-z-]*\d\w*|15 m|10-30 cm|95 %|W m-2", " ", text)
    # (names containing digits such as ERA5, CLASS4GL, G4 or ES-LM2 are labels, not results)
    for tok in re.findall(r"-?\d+(?:\.\d+)?", scrubbed):
        d = len(tok.split(".")[1]) if "." in tok else 0
        if not any(abs(round(v, d) - float(tok)) < 10 ** -d * 0.51 for v in values):
            raise ValueError(f"Ungrounded number in answer: {tok}")
    return text


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("run_dirs", type=Path, nargs="+", help="one or more pilot run directories (one per event day)")
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--g6", type=Path, help="G6 report from score_g6.py")
    p.add_argument("--exclude", action="append", default=[], help="DAY=reason for an event day that was not simulated")
    p.add_argument("--out", type=Path, help="output directory (default: the single run directory)")
    a = p.parse_args()
    out = a.out or (a.run_dirs[0] if len(a.run_dirs) == 1 else None)
    if out is None:
        p.error("--out is required with several run directories")
    out.mkdir(parents=True, exist_ok=True)
    g6 = json.loads(a.g6.read_text()) if a.g6 else None
    excluded = dict(e.split("=", 1) for e in a.exclude)
    report = score(a.run_dirs, a.archive, g6, excluded)
    text = grounded(explain(report), report)
    (out / "gate_report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    (out / "answer.txt").write_text(text + "\n")
    print(text)
