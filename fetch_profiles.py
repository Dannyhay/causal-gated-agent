"""Retrieve synchronized ERA5 pressure and surface fields for soil-complete mornings."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, is_zipfile

import numpy as np
import pandas as pd
import xarray as xr

PILOT=pd.Timestamp("2022-07-13")
LEVELS=[1000,975,950,925,900,875,850,825,800,750,700,600,500]
HOURS=[6,7,8,9]
FIELDS={
    "pressure": {"t":"temperature","q":"specific_humidity","z":"geopotential",
                 "u":"u_component_of_wind","v":"v_component_of_wind","w":"vertical_velocity"},
    "single": {"sp":"surface_pressure","t2m":"2m_temperature","d2m":"2m_dewpoint_temperature",
               "blh":"boundary_layer_height","z":"geopotential"}}
UNITS={"t":"K","q":"kg kg**-1","z":"m**2 s**-2","u":"m s**-1","v":"m s**-1",
       "w":"Pa s**-1","sp":"Pa","t2m":"K","d2m":"K","blh":"m"}


def batches(calendar):
    days=pd.DatetimeIndex(pd.to_datetime(pd.read_csv(calendar).day)).sort_values()
    if days.has_duplicates or PILOT not in days:
        raise ValueError("Invalid seasonal calendar")
    yield "pilot",pd.DatetimeIndex([PILOT])
    rest=days.drop(PILOT)
    for month in rest.to_period("M").unique():
        yield str(month),rest[rest.to_period("M")==month]


def hours(days,which=HOURS):
    return pd.DatetimeIndex([d+pd.Timedelta(hours=h) for d in days for h in which])


def point(path,kind,days,which=HOURS):
    with xr.open_dataset(path) as ds:
        x=ds.sel(latitude=40.,longitude=-5.75).load()
    expected=hours(days,which)
    times=pd.DatetimeIndex(x.valid_time.values)
    if times.has_duplicates or set(times)!=set(expected):
        raise ValueError(f"Wrong timestamps in {path}")
    if kind=="pressure" and set(x.pressure_level.values)!=set(LEVELS):
        raise ValueError("Wrong pressure levels")
    for key in FIELDS[kind]:
        if x[key].attrs.get("units")!=UNITS[key]:
            raise ValueError(f"Unexpected units for {key}")
    return x.sortby("valid_time")


def above_ground(p,s):
    height=(p.z-s.z)/9.80665
    mask=(p.pressure_level*100 < s.sp)&(height>0)
    ok=mask.copy()
    for key in FIELDS["pressure"]:
        ok=ok & np.isfinite(p[key])
    for key in FIELDS["single"]:
        if not np.isfinite(s[key]).all():
            raise ValueError(f"Missing surface field {key}")
    if (ok.sum("pressure_level")<4).any():
        raise ValueError("Insufficient above-ground levels")
    prof=p[list(FIELDS["pressure"])].where(ok)
    prof["height_agl_m"]=height.where(ok)
    prof["theta_K"]=prof.t*(1000/prof.pressure_level)**(287.05/1004.)
    prof["surface_pressure_Pa"]=s.sp
    prof["surface_geopotential"]=s.z
    for name in ["t2m","d2m","blh"]:
        prof[name]=s[name]
    return prof


def fetch(directory,label,days,kind):
    path=directory/f"{label}_{kind}.nc"
    if path.exists():
        return point(path,kind,days)
    import cdsapi
    request=dict(product_type=["reanalysis"],variable=list(FIELDS[kind].values()),year=[str(days[0].year)],
                 month=[f"{days[0].month:02}"],day=[f"{d.day:02}" for d in days],
                 time=[f"{h:02}:00" for h in HOURS],area=[40.25,-6.,39.75,-5.5],
                 data_format="netcdf",download_format="unarchived")
    if kind=="pressure":
        request["pressure_level"]=list(map(str,LEVELS))
    with TemporaryDirectory(dir=directory) as temp:
        tmp=Path(temp)/"data.nc"
        cdsapi.Client(timeout=30,retry_max=1,quiet=True).retrieve(
            f"reanalysis-era5-{kind}-levels",request,str(tmp))
        if is_zipfile(tmp):
            with ZipFile(tmp) as z:
                files=[]
                for i,name in enumerate(z.namelist()):
                    if name.endswith(".nc"):
                        dest=Path(temp)/f"{i}.nc"
                        dest.write_bytes(z.read(name))
                        with xr.open_dataset(dest) as part:
                            files.append(part.load())
            xr.merge(files,compat="no_conflicts").to_netcdf(tmp,mode="w")
        data=point(tmp,kind,days)
        tmp.replace(path)
    return data


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("--calendar",type=Path,default=Path(__file__).parent/"results/calendar.csv")
    p.add_argument("--pilot-only",action="store_true")
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    for label,days in batches(a.calendar):
        pl=fetch(a.out,label,days,"pressure")
        sl=fetch(a.out,label,days,"single")
        merged=above_ground(pl,sl)
        tmp=a.out/f"{label}_above_ground.partial.nc"
        merged.to_netcdf(tmp)
        tmp.replace(a.out/f"{label}_above_ground.nc")
        if a.pilot_only:
            break
