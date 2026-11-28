"""Prepare the ES-LM2 soil-complete calendar, uncertainty and paired wind diagnostics."""
import argparse
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

from paired_towers import read_tower, SOIL, DAYS


def wind(archive):
    with ZipFile(archive) as z:
        member, = [n for n in z.namelist() if "_FLUXMET_HH_" in n]
        with z.open(member) as stream:
            x = pd.read_csv(stream, usecols=["TIMESTAMP_START","WD"],na_values=-9999)
    x.index = pd.to_datetime(x.TIMESTAMP_START.astype(str),format="%Y%m%d%H%M")
    return x.WD.where(x.WD.between(0,360))


def summarize(archives, out):
    tables = {}
    for site in ["ES-LM1","ES-LM2"]:
        path, = archives.glob(f"*_{site}_*.zip")
        x = read_tower(path)
        x["WD"] = wind(path)
        tables[site] = x
    x = tables["ES-LM2"]
    mornings=x.between_time("06:00","09:00",inclusive="left")[SOIL].resample("D")
    soil=mornings.mean().where(mornings.count().eq(6))
    eligible=soil.dropna().loc["2015":"2022"]
    eligible=eligible[eligible.index.month.isin([6,7,8])]
    eligible.index.to_series().dt.strftime("%Y-%m-%d").to_csv(out/"calendar.csv",index=False,header=["day"])
    rows=[]
    for day in DAYS.intersection(eligible.index):
        years=[]
        for y in range(soil.index.year.min(),day.year):
            center=day.replace(year=y)
            week=soil.loc[center-pd.Timedelta(days=3):center+pd.Timedelta(days=3)]
            if week.count().min()>=5:
                years.append(week.median().rename(y))
        ref=pd.DataFrame(years)
        for c in SOIL:
            v=ref[c]
            loo=[v.drop(y).median() for y in v.index]
            rows.append(dict(day=day.date(),sensor=c,n=len(v), years=" ".join(map(str,v.index)),
                anomaly_vol_pp=soil.at[day,c]-v.median(),reference_min_vol_pct=v.min(),
                reference_max_vol_pct=v.max(),loo_min_vol_pct=min(loo),loo_max_vol_pct=max(loo)))
    pd.DataFrame(rows).to_csv(out/"reference_sensitivity.csv",index=False)
    a,b=tables.values()
    rows=[]
    for day in DAYS:
        slots=pd.date_range(day+pd.Timedelta(hours=12),periods=10,freq="30min")
        m,n=a.reindex(slots),b.reindex(slots)
        cols=["H_F_MDS","LE_F_MDS"]
        ok=m[cols].notna().all(axis=1)&n[cols].notna().all(axis=1)&m.SW_IN_F_MDS.ge(100)&n.SW_IN_F_MDS.ge(100)
        if ok.sum()<6:
            continue
        for t in slots[ok]:
            wd=n.at[t,"WD"]
            sector="missing" if pd.isna(wd) else ["N","E","S","W"][int((wd+45)%360//90)]
            rows.append(dict(day=day.date(),sector=sector,H=m.at[t,cols[0]]-n.at[t,cols[0]],LE=m.at[t,cols[1]]-n.at[t,cols[1]]))
    raw=pd.DataFrame(rows)
    summary=raw.groupby("sector").agg(slots=("day","size"),days=("day","nunique"),H_W_m2=("H","mean"),LE_W_m2=("LE","mean"))
    summary.to_csv(out/"wind_sectors.csv")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archives",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    args.out.mkdir(exist_ok=True,parents=True)
    summarize(args.archives,args.out)
