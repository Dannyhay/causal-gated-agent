"""Calculate coincident afternoon flux contrasts and morning soil profiles."""
import argparse
from pathlib import Path
from zipfile import ZipFile

import pandas as pd


SOIL = [f"SWC_F_MDS_{i}" for i in range(1, 5)]
MEASURED = [*SOIL, "H_F_MDS", "LE_F_MDS", "SW_IN_F_MDS"]
DAYS = pd.date_range("2022-07-08", "2022-07-17").union(pd.date_range("2022-06-12", "2022-06-18"))


def read_tower(archive):
    with ZipFile(archive) as z:
        member, = [n for n in z.namelist() if "_FLUXMET_HH_" in n]
        with z.open(member) as f:
            table = pd.read_csv(f, na_values=-9999, usecols=["TIMESTAMP_START", *MEASURED,
                                *(c+"_QC" for c in MEASURED), "H_CORR", "LE_CORR"])
    table.index = pd.to_datetime(table.pop("TIMESTAMP_START").astype(str), format="%Y%m%d%H%M")
    if not table.index.is_unique:
        raise ValueError("Duplicate tower intervals")
    for c in MEASURED:
        table[c] = table[c].where(table[c+"_QC"].eq(0))
    return table


def soil_profiles(table, site):
    morning = table.between_time("06:00", "09:00", inclusive="left")[SOIL]
    grouped = morning.resample("D")
    daily = grouped.mean().where(grouped.count().eq(6))
    rows = []
    for day in DAYS:
        refs = {}
        for year in range(daily.index.year.min(),day.year):
            center = day.replace(year=year)
            week = daily.loc[center-pd.Timedelta(days=3):center+pd.Timedelta(days=3)]
            if week.count().min() >= 5:
                refs[year] = week.median()
        ref = pd.DataFrame(refs).median(axis=1).reindex(SOIL) if len(refs)>=3 else pd.Series(index=SOIL,dtype=float)
        for c in SOIL:
            rows.append(dict(site=site, day=day.date(), sensor=c,
                             obs_m3_m3=daily.at[day,c]/100, reference_m3_m3=ref[c]/100,
                             common_years=" ".join(map(str,refs))))
    return rows


def flux_targets(a,b):
    fields = ["H_F_MDS","LE_F_MDS","H_CORR","LE_CORR"]
    rows = []
    for day in DAYS:
        slots = pd.date_range(day+pd.Timedelta(hours=12), periods=10, freq="30min")
        x,y = a.reindex(slots),b.reindex(slots)
        ok = x.SW_IN_F_MDS.ge(100) & y.SW_IN_F_MDS.ge(100)
        ok &= x[fields[:2]].notna().all(axis=1) & y[fields[:2]].notna().all(axis=1)
        delta = (x[fields]-y[fields]).loc[ok]
        row = dict(day=day.date(), matched_slots=len(delta), eligible=len(delta)>=6)
        for f in fields:
            row[f] = delta[f].mean() if row["eligible"] and delta[f].count()==len(delta) else None
        rows.append(row)
    return pd.DataFrame(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archives",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    tables={}
    profiles=[]
    for site in ("ES-LM1","ES-LM2"):
        path,=args.archives.glob(f"*_{site}_*.zip")
        tables[site]=read_tower(path)
        profiles.extend(soil_profiles(tables[site],site))
    pd.DataFrame(profiles).to_csv(args.out/"morning_soil.csv",index=False)
    flux_targets(*tables.values()).to_csv(args.out/"paired_flux.csv",index=False)
