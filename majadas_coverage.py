"""Compare measured intervals in each Majadas archive, retaining site identity."""
import json
import sys
from pathlib import Path
from zipfile import ZipFile

import pandas as pd


def check(path):
    with ZipFile(path) as z:
        name, = [n for n in z.namelist() if "_FLUXMET_HH_" in n]
        with z.open(name) as f:
            cols = ["TA_F_MDS", "H_F_MDS", "LE_F_MDS", "SWC_F_MDS_1"]
            df = pd.read_csv(f, usecols=["TIMESTAMP_START", *cols, *(c+"_QC" for c in cols)], na_values=-9999)
    df.index = pd.to_datetime(df.pop("TIMESTAMP_START").astype(str), format="%Y%m%d%H%M")
    grid = pd.date_range("2022-06-01", "2022-09-01", freq="30min", inclusive="left")
    df = df.reindex(grid)
    measured = pd.DataFrame({c:df[c].notna() & df[c+"_QC"].eq(0) for c in cols})
    counts = measured.resample("D").sum()
    zero = counts.TA_F_MDS.eq(0)
    gaps = [[str(g.index[0].date()),str(g.index[-1].date())] for _,g in zero.groupby(zero.ne(zero.shift()).cumsum()) if g.iloc[0]]
    partial = counts.index[counts.TA_F_MDS.between(1,43)]
    return dict(source=name, no_measured_TA=gaps, partial_TA_days_below_44=[str(d.date()) for d in partial],
                measured_slots_July_8_12={c:int(n) for c,n in counts.loc["2022-07-08":"2022-07-12"].sum().items()},
                expected_slots_July_8_12=240)


if __name__ == "__main__":
    print(json.dumps([check(Path(p)) for p in sys.argv[1:]], indent=2))
