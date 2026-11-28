"""G6 (counterfactual contrast) for ES-LM2 event mornings, per configs/gates.yaml and amendment 2026-11-27.

    python score_g6.py TOWER_ARCHIVE OUT.json [--days 2022-07-13 ...]

Frozen rule (G6): "At least one perturbed layer exceeds both documented same-probe repeatability and
reference uncertainty (95% interval across bootstrapped common years); unverified repeatability yields
inconclusive." Amendment: median estimand; report common-year count, interannual range and
leave-one-year-out median range with any bootstrap interval; undocumented repeatability or an
unresolved reference -> inconclusive.

Reference construction is the one behind results/morning_soil.csv (paired_towers.soil_profiles):
morning = 06:00-08:30 site-clock starts, all 6 half-hours measured (QC 0); for each prior year, the
+-3-day window around the calendar date counts if every depth has >= 5 valid mornings ("common year");
one median per year; reference = median of the year medians; >= prior_min_years common years.
Bootstrap: resample common years with replacement (10,000 draws, fixed seed), median of the year
medians, 2.5-97.5 percentiles. Model layers: wg = 5 cm; w2 = trapezoidal mean of 10, 20, 30 cm,
bootstrapped jointly by year.

Repeatability is read from configs/probe_repeatability.json if present (value in m3 m-3 and a source).
The ES-LM2 metadata (BIFVARINFO) lists the probe model as "SWC-Other", so no repeatability is documented
in the archive; G6 is then inconclusive by rule, whatever the reference contrast shows.
"""
import argparse
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
SOIL = [f"SWC_F_MDS_{i}" for i in range(1, 5)]
DEPTH = dict(zip(SOIL, ["5 cm", "10 cm", "20 cm", "30 cm"]))
B, SEED = 10000, 0


def mornings(archive):
    with ZipFile(archive) as z:
        name, = [n for n in z.namelist() if "_ES-LM2_FLUXNET_FLUXMET_HH_" in n]
        x = pd.read_csv(z.open(name), usecols=["TIMESTAMP_START", *SOIL, *(c + "_QC" for c in SOIL)], na_values=-9999)
        meta = pd.read_csv(z.open([n for n in z.namelist() if "BIFVARINFO_HH" in n][0]))
    x.index = pd.to_datetime(x.pop("TIMESTAMP_START").astype(str), format="%Y%m%d%H%M")
    for c in SOIL:
        x[c] = x[c].where(x[c + "_QC"].eq(0))
    m = x.between_time("06:00", "09:00", inclusive="left")[SOIL]
    g = m.resample("D")
    models = {}
    for gid, grp in meta.groupby("GROUP_ID"):
        d = dict(zip(grp.VARIABLE, grp.DATAVALUE))
        if d.get("VAR_INFO_VARNAME") in SOIL:
            models[d["VAR_INFO_VARNAME"]] = dict(model=d.get("VAR_INFO_MODEL"), locations=d.get("VAR_INFO_AGG_NUMLOC"),
                                                 height_m=d.get("VAR_INFO_HEIGHT"))
    return g.mean().where(g.count().eq(6)) / 100., models


def w2(v):
    return (v[..., 1] + 2 * v[..., 2] + v[..., 3]) / 4


def day_contrast(daily, day, min_years, rng):
    day = pd.Timestamp(day)
    per_year = {}
    for year in range(daily.index.year.min(), day.year):
        c = day.replace(year=year)
        week = daily.loc[c - pd.Timedelta(days=3):c + pd.Timedelta(days=3)]
        if week.count().min() >= 5:
            per_year[year] = week.median().to_numpy()
    obs = daily.loc[day].to_numpy() if day in daily.index else np.full(4, np.nan)
    years = sorted(per_year)
    out = dict(day=str(day.date()), common_years=years, n_common_years=len(years))
    if len(years) < min_years or not np.isfinite(obs).all():
        out.update(resolved=False, reason="fewer common years than required" if len(years) < min_years else "event morning incomplete")
        return out
    Y = np.array([per_year[y] for y in years])                    # years x depths
    ref = np.median(Y, axis=0)
    draws = np.median(Y[rng.integers(0, len(years), size=(B, len(years)))], axis=1)   # B x depths
    loo = np.array([np.median(np.delete(Y, i, 0), axis=0) for i in range(len(years))])
    layers = {}
    for j, c in enumerate(SOIL):
        lo, hi = np.percentile(draws[:, j], [2.5, 97.5])
        layers[DEPTH[c]] = dict(obs=float(obs[j]), reference=float(ref[j]), anomaly=float(obs[j] - ref[j]),
                                boot95=[float(lo), float(hi)], outside_reference_interval=bool(obs[j] < lo or obs[j] > hi),
                                interannual_range=[float(Y[:, j].min()), float(Y[:, j].max())],
                                loo_median_range=[float(loo[:, j].min()), float(loo[:, j].max())])
    # model layers: wg (5 cm) and w2 (10-30 cm trapezoid), w2 bootstrapped jointly by year
    yw2 = w2(Y)
    dw2 = np.median(yw2[rng.integers(0, len(years), size=(B, len(years)))], axis=1)
    lo, hi = np.percentile(dw2, [2.5, 97.5])
    ow2 = float(w2(obs))
    model_layers = dict(
        wg=dict(layers["5 cm"]),
        w2=dict(obs=ow2, reference=float(np.median(yw2)), anomaly=float(ow2 - np.median(yw2)), boot95=[float(lo), float(hi)],
                outside_reference_interval=bool(ow2 < lo or ow2 > hi),
                interannual_range=[float(yw2.min()), float(yw2.max())],
                loo_median_range=[float(min(np.median(np.delete(yw2, i)) for i in range(len(yw2)))),
                                  float(max(np.median(np.delete(yw2, i)) for i in range(len(yw2))))]))
    out.update(resolved=True, layers=layers, model_layers=model_layers,
               note="w2 reference is the median of yearly trapezoids; it can differ slightly from the trapezoid of per-depth medians used by the pilot")
    return out


def score(archive, days):
    gates = (ROOT / "configs/gates.yaml").read_text()
    min_years = int(float(gates.split("prior_min_years:")[1].split(",")[0]))
    daily, models = mornings(archive)
    rep_file = ROOT / "configs/probe_repeatability.json"
    rep = json.loads(rep_file.read_text()) if rep_file.exists() else None
    rng = np.random.default_rng(SEED)
    per_day = [day_contrast(daily, d, min_years, rng) for d in days]
    for d in per_day:
        if not d["resolved"]:
            d["verdict"] = "inconclusive"
            continue
        contrast = [k for k, v in d["model_layers"].items() if v["outside_reference_interval"]]
        d["layers_outside_reference_interval"] = contrast
        if rep is None:
            d["verdict"], d["reason"] = "inconclusive", "same-probe repeatability not documented"
        else:
            exceed = [k for k in contrast if abs(d["model_layers"][k]["anomaly"]) > rep["value_m3_m3"]]
            d["verdict"] = "pass" if exceed else "fail"
            d["layers_passing"] = exceed
    verdicts = [d["verdict"] for d in per_day]
    overall = "fail" if "fail" in verdicts and "pass" not in verdicts else ("pass" if verdicts and all(v == "pass" for v in verdicts) else "inconclusive")
    return dict(gate="G6", verdict=overall, probe_metadata=models, repeatability=rep,
                bootstrap=dict(draws=B, seed=SEED, percentiles=[2.5, 97.5]), prior_min_years=min_years, days=per_day)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("archive", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--days", nargs="+", default=[f"2022-07-{d}" for d in range(13, 18)])
    a = p.parse_args()
    r = score(a.archive, a.days)
    a.out.write_text(json.dumps(r, indent=2, allow_nan=False))
    print("G6", r["verdict"])
    for d in r["days"]:
        if d["resolved"]:
            ml = d["model_layers"]
            print(d["day"], d["verdict"], f"years={d['n_common_years']}",
                  " ".join(f"{k}: {v['anomaly']*100:+.2f} pp [{v['boot95'][0]*100:.2f},{v['boot95'][1]*100:.2f}] obs {v['obs']*100:.2f}"
                           f"{' OUT' if v['outside_reference_interval'] else ''}" for k, v in ml.items()))
        else:
            print(d["day"], d["verdict"], d.get("reason"))
