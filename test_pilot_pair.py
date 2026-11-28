"""Exercise the pilot pipeline with an explicitly synthetic atmospheric column."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import xarray as xr

from fetch_profiles import PILOT, HOURS, LEVELS, UNITS
from pilot_pair import run
import pandas as pd


def fixture(directory):
    times=[PILOT+pd.Timedelta(hours=h) for h in HOURS]
    lev=np.array(LEVELS)
    z=8000*np.log(985/lev)
    theta=np.where(z<600,308.,310.+0.004*(z-600))
    fields=dict(t=theta*(lev/1000.)**(287.05/1004.),q=np.maximum(.003,.009-1.e-6*z),
                u=np.full(len(z),3.),v=np.full(len(z),2.),w=np.zeros(len(z)),z=(z+265.)*9.80665)
    coords=dict(valid_time=times,pressure_level=lev,latitude=[40.],longitude=[-5.75])
    pl=xr.Dataset(coords=coords)
    for k,v in fields.items():
        pl[k]=(tuple(coords),np.tile(v,(len(times),1))[:,:,None,None],dict(units=UNITS[k]))
    pl.to_netcdf(directory/"pilot_pressure.nc")
    del coords["pressure_level"]
    sl=xr.Dataset(coords=coords)
    for k,v in dict(sp=98500.,t2m=306.,d2m=283.,z=265*9.80665,blh=600.).items():
        sl[k]=(tuple(coords),np.full((len(times),1,1),v),dict(units=UNITS[k]))
    sl.to_netcdf(directory/"pilot_single.nc")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("package",type=Path)
    p.add_argument("archive",type=Path)
    a=p.parse_args()
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        fixture(root)
        run(a.package,a.archive,root,root/"output",fixture=True)
        card=json.loads((root/"output/run_card.json").read_text())
        assert card["changed_inputs"]=={"full":["w2","wg"],"robust20_only":["w2"],"w2_only":["w2"],"wg_only":["wg"]}
        n=card["sweep"]["n_parameter_sets"]
        assert n==12, n
        traj=list((root/"output/trajectories").glob("*.csv"))
        assert len(traj)==5*n and all(len(pd.read_csv(f))==480 for f in traj[:5])
        base=card["preregistered_baseline"]["exploratory_paired_metrics"]
        assert all(m["control_minus_reference"] is not None for v in base.values() for k,m in v.items() if k in ("T15_K","H","LE"))
        table=pd.read_csv(root/"output/sweep.csv")
        assert len(table)==4*n and table[["dT15_K","dH","dLE"]].notna().all().all()
        print(f"PASS: synthetic column, {5*n} 480-step CLASS trajectories over {n} soil-parameter sets, four paired variants.")
