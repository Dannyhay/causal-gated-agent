"""Audit ES-LM2 summer observations and detect runs of hot days."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pandas as pd

FIELDS = ["TA_F_MDS", "SWC_F_MDS_1", "H_F_MDS", "LE_F_MDS",
          "G_F_MDS", "VPD_F_MDS", "SWC_F_MDS_2", "SWC_F_MDS_3", "SWC_F_MDS_4", "NETRAD"]


def heat_runs(hot):
    events = []
    for _, group in hot.groupby(hot.ne(hot.shift()).cumsum()):
        if group.iloc[0] and len(group) >= 3:
            events.append((group.index[0], group.index[-1]))
    return events


def audit(path, year):
    qc = [v + "_QC" for v in FIELDS if v != "NETRAD"]
    with ZipFile(path) as archive:
        member, = [n for n in archive.namelist() if "ES-LM2_FLUXNET_FLUXMET_HH_" in n]
        with archive.open(member) as stream:
            data = pd.read_csv(stream, usecols=["TIMESTAMP_START", *FIELDS, *qc],
                               na_values=-9999)
    data.index = pd.to_datetime(data.pop("TIMESTAMP_START").astype(str), format="%Y%m%d%H%M")
    if not data.index.is_unique or not data.index.floor("30min").equals(data.index):
        raise ValueError("Duplicate or misaligned half-hourly timestamps")
    obs = data[FIELDS].copy()
    for col in FIELDS[:-1]:
        obs[col] = obs[col].where(data[col + "_QC"].eq(0))
    start, stop = pd.Timestamp(year, 6, 1), pd.Timestamp(year, 9, 1)
    slots = pd.date_range(start, stop, freq="30min", inclusive="left")
    summer = obs.reindex(slots)
    t = obs["TA_F_MDS"].resample("D")
    daily = t.max().where(t.count().ge(44))
    jja = daily[daily.index.month.isin([6, 7, 8])]
    counts = jja.groupby(jja.index.year).count()
    prior = counts[(counts.index < year) & (counts >= 80)].index
    if len(prior) < 3:
        raise ValueError("Fewer than three eligible prior summers")
    baseline = jja[jja.index.year.isin(prior)].dropna()
    threshold = baseline.quantile(.90)
    target = daily.reindex(pd.date_range(start, stop, inclusive="left"))
    events = []
    for first, last in heat_runs(target.gt(threshold)):
        window = summer.loc[first:last + pd.Timedelta(hours=23, minutes=30)]
        # Match the first observed event morning to the same calendar week
        # and clock hours in prior summers. Each reference year gets one vote.
        soil_summary = {}
        for sensor in [col for col in FIELDS if col.startswith("SWC_")]:
            soil = obs[sensor]
            morning = soil[(soil.index.hour >= 6) & (soil.index.hour < 9)]
            daily_soil = morning.resample("D").mean().where(morning.resample("D").count().eq(6))
            reference = []
            for y in prior:
                center = first.replace(year=int(y))
                week = daily_soil.loc[center - pd.Timedelta(days=3):center + pd.Timedelta(days=3)]
                if week.count() >= 5:
                    reference.append(week.median())
            soil_now = daily_soil.get(first)
            soil_summary[sensor] = dict(valid_reference_years=len(reference),
                                event_morning_vol_pct=float(soil_now) if pd.notna(soil_now) else None,
                                reference_median_vol_pct=float(pd.Series(reference).median())
                                if len(reference) >= 3 else None)
        events.append(dict(start=str(first.date()), end=str(last.date()),
                           morning_soil_by_sensor=soil_summary,
                           confirmed_start=pd.notna(target.get(first - pd.Timedelta(days=1))),
                           confirmed_end=pd.notna(target.get(last + pd.Timedelta(days=1))),
                           days=len(window)//48, peak_C=float(target[first:last].max()),
                           observed_fraction=window.notna().mean().to_dict()))
    return dict(site="ES-LM2", year=year, source_member=member,
                archive_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                baseline_days_by_year={str(y): int(counts[y]) for y in prior},
                threshold_C=float(threshold), valid_target_days=int(target.count()),
                expected_half_hours=len(slots), observed_fraction=summer.notna().mean().to_dict(),
                events=events)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--year", type=int, default=2022)
    args = parser.parse_args()
    print(json.dumps(audit(args.archive, args.year), indent=2, allow_nan=False))
