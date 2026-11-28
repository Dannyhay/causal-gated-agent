"""Run the preregistered July pilot as an exploratory paired CLASS experiment."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import warnings
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np
import pandas as pd

from fetch_profiles import PILOT, point, above_ground

ROOT = Path(__file__).resolve().parent
CASE_TIME = PILOT + pd.Timedelta(hours=8)
TILES = ["LEveg","LEsoil","LEliq"]
SWEEP = ROOT/"configs/pilot_sweep.json"
RD, RV, CP, G = 287., 461.5, 1005., 9.81   # CLASS constants (Rd, Rv, cp, g)
KAPPA = RD/CP


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def tower(path, case_time=CASE_TIME):
    forcing = ["SW_IN_F_MDS","LW_IN_F_MDS"]
    temp = ["TS_F_MDS_2","TS_F_MDS_5"]
    flux = ["TA_F_MDS","H_F_MDS","LE_F_MDS"]
    fields = forcing + temp + flux
    with ZipFile(path) as archive:
        name, = [n for n in archive.namelist() if "_ES-LM2_FLUXNET_FLUXMET_HH_" in n]
        with archive.open(name) as f:
            header = pd.read_csv(f,nrows=0).columns
        # Station pressure (kPa). PA_F is the gap-filled product; it is used only where its QC flag
        # marks a measurement, if a QC column exists.
        pa = next((c for c in ["PA_F","PA"] if c in header),None)
        if pa is None:
            raise ValueError("Tower archive has no station pressure (PA_F or PA)")
        extra = [pa] + ([pa+"_QC"] if pa+"_QC" in header else [])
        with archive.open(name) as f:
            x = pd.read_csv(f,usecols=["TIMESTAMP_START","LW_OUT",*fields,*(c+"_QC" for c in fields),*extra],na_values=-9999)
    x.index = pd.to_datetime(x.TIMESTAMP_START.astype(str),format="%Y%m%d%H%M") - pd.Timedelta(hours=1)
    for c in fields:
        x[c]=x[c].where(x[c+"_QC"].eq(0))
    # Last complete interval before initialization. LW_OUT supplies a blackbody skin-temperature proxy.
    if pa+"_QC" in x:
        x[pa]=x[pa].where(x[pa+"_QC"].eq(0))
    x["PA_Pa"]=x[pa]*1000.
    init = x.loc[case_time-pd.Timedelta(minutes=30)].copy()
    init.attrs["PA_source"]=pa
    if not np.isfinite(init[[*temp,"LW_OUT"]]).all() or init.LW_OUT<=0:
        raise ValueError("Missing initialization temperatures")
    if not 80000<init.PA_Pa<105000:
        raise ValueError("Missing or implausible station pressure at initialization")
    bins=x.reindex(pd.date_range(case_time,periods=16,freq="30min"))
    if not np.isfinite(bins[forcing]).all().all():
        raise ValueError("Missing measured radiation")
    return init,bins


def _w2(v):
    # Trapezoidal mean over the measured 10-30 cm interval only.
    return float((v[1]+2*v[2]+v[3])/4)


def states(path, wsat=0.38, day=PILOT):
    """Control and reference soil states for one event morning, with single-layer attribution variants."""
    x=pd.read_csv(path)
    x=x[(x.site=="ES-LM2") & (x.day==str(pd.Timestamp(day).date()))].set_index("sensor")
    x=x.loc[[f"SWC_F_MDS_{n}" for n in range(1,5)]]
    obs,ref=x.obs_m3_m3.to_numpy(),x.reference_m3_m3.to_numpy()
    for v in (obs,ref):
        if not np.isfinite(v).all() or len(v)!=4 or not ((v>0)&(v<wsat)).all():
            raise ValueError("Invalid soil profile")
    mixed=obs.copy()
    mixed[2]=ref[2]
    result=dict(control=dict(wg=float(obs[0]),w2=_w2(obs)),
                full=dict(wg=float(ref[0]),w2=_w2(ref)),
                wg_only=dict(wg=float(ref[0]),w2=_w2(obs)),
                w2_only=dict(wg=float(obs[0]),w2=_w2(ref)),
                robust20_only=dict(wg=float(obs[0]),w2=_w2(mixed)))
    expected=dict(full={"wg","w2"},wg_only={"wg"},w2_only={"w2"},robust20_only={"w2"})
    return result,expected


def initialize(ds, station_pressure, mode="profile", case_time=CASE_TIME):
    """Initial CLASS atmosphere from ERA5, placed over the tower rather than the ERA5 cell.

    The ERA5 cell terrain differs from the tower elevation, so heights above ERA5 ground are shifted
    by the hypsometric thickness between ERA5 surface pressure and the measured station pressure, and
    the morning mixed layer is extended down to the tower (same theta, q, u, v; h increased by the
    same offset). Potential temperature is referenced to the tower surface pressure, as CLASS uses
    theta with Ps as reference (qsat(theta, Ps), esat(theta), T = theta (p/Ps)^kappa).

    mode="profile": CLASS4GL sw_ap with the full ERA5 column above h (free-atmosphere structure kept).
    mode="fit": previous behaviour, one lapse rate from the three levels above h.
    """
    if mode not in ("profile","fit"):
        raise ValueError(mode)
    p=ds.sel(valid_time=case_time)
    sp=float(p.surface_pressure_Pa)
    ps=float(station_pressure)
    frame=p[["height_agl_m","q","u","v","w","t"]].to_dataframe().dropna().sort_values("height_agl_m")
    frame["p_Pa"]=frame.index.to_numpy(dtype=float)*100.
    tv=float(p.t2m)*(1+0.61*float(frame.q.iloc[0]))
    offset=RD*tv/G*np.log(ps/sp)               # >0 when the tower is below the ERA5 cell terrain
    frame["z"]=frame.height_agl_m+offset
    frame=frame[frame.z>0]
    frame["theta"]=frame.t*(ps/frame.p_Pa)**KAPPA
    h=float(p.blh)+offset
    z=frame.z.to_numpy()
    if h<=0 or not 0<z[0]<h or (z>h).sum()<3:
        raise ValueError("ERA5 does not resolve both the mixed layer and free atmosphere")
    above=frame[frame.z>h].iloc[:3]
    below=frame[frame.z<h]
    values={}
    for col,slope in [("theta","gammatheta"),("q","gammaq"),("u","gammau"),("v","gammav")]:
        # Integrate the sampled column below h with constant endpoint continuation (down to the tower).
        zz=np.r_[0,below.z,h]
        vv=np.r_[below[col].iloc[0],below[col],below[col].iloc[-1]]
        value=float(np.trapezoid(vv,zz)/h)
        gradient, intercept=np.polyfit(above.z,above[col],1)
        values.update({col:value,slope:float(gradient),"d"+col:float(intercept+gradient*h-value)})
    if values["dtheta"]<=0.1:
        raise ValueError("ERA5 column does not support a thermal inversion of at least 0.1 K at h")
    if mode=="fit" and values["gammatheta"]<=0:
        raise ValueError("Three-level free-atmosphere fit does not support a positive lapse rate")
    # Hydrostatic omega -> geometric vertical velocity at h, then CLASS ws=-divU*h.
    rho=frame.p_Pa/(RD*frame.t*(1+0.61*frame.q))
    vertical=np.interp(h,z,-frame.w/(rho*G))
    values.update(h=h,Ps=ps,sp=ps,divU=float(-vertical/h))
    profile=None
    if mode=="profile":
        rho_ml=ps/(RD*values["theta"]*(1+0.61*values["q"]))
        ph=ps-rho_ml*G*h
        head=pd.DataFrame(dict(z=[2.,h,h],p=[ps,ph,ph-0.1],
            **{k:[values[k],values[k],values[k]+values["d"+k]] for k in ["theta","q","u","v"]}))
        tail=frame[frame.z>h+1.][["z","p_Pa","theta","q","u","v"]].rename(columns={"p_Pa":"p"})
        profile=pd.concat([head,tail],ignore_index=True).astype(float)
    diagnostics=dict(mode=mode,era5_surface_pressure_Pa=sp,station_pressure_Pa=ps,terrain_offset_m=float(offset),
                     era5_blh_m=float(p.blh),theta_reference="station surface pressure",
                     profile_levels_above_h=0 if profile is None else int(len(profile)-3))
    return values,profile,diagnostics


def simulate(package, atmosphere, init, bins, soil, soil_parameters, profile=None, day=PILOT):
    sys.path.insert(0,str(package.resolve()))
    from class_core import core, upstream_example
    class TowerModel(core.model):
        def run_radiation(self):
            super().run_radiation()
            row=bins.iloc[int(self.t*self.dt//1800)]
            self.Swin=float(row.SW_IN_F_MDS)
            self.Lwin=float(row.LW_IN_F_MDS)
            self.Swout=self.alpha*self.Swin
            self.Q=self.Swin-self.Swout+self.Lwin-self.Lwout
    x=upstream_example()
    x.dt=60
    x.runtime=8*3600
    x.tstart=8
    x.lat,x.lon=39.934592,-5.775881
    x.doy=pd.Timestamp(day).dayofyear
    x.fc=2*7.292115e-5*np.sin(np.deg2rad(x.lat))
    x.sw_rad=x.sw_sl=x.sw_ls=x.sw_ml=True
    x.sw_lit=True
    x.wfc,x.wwilt,x.wsat=soil_parameters["wfc"],soil_parameters["wwilt"],soil_parameters["wsat"]
    x.LAI,x.cveg=0.4,0.2
    x.z0m,x.z0h=0.87,0.087
    x.Tsoil,x.T2=init.TS_F_MDS_2+273.15,init.TS_F_MDS_5+273.15
    x.Ts=(init.LW_OUT/5.67e-8)**0.25
    for k,v in {**atmosphere,**soil}.items():
        setattr(x,k,v)
    x.sw_ap=profile is not None
    if x.sw_ap:
        x.air_ap=profile.copy(deep=True)   # CLASS4GL edits its profile while integrating
    model=TowerModel(x)
    with open(os.devnull,"w") as quiet, contextlib.redirect_stdout(quiet), warnings.catch_warnings(record=True) as caught:
        # Under pandas copy-on-write, CLASS4GL's chained assignments in sw_ap silently do nothing.
        # Make that an error so an unpatched core cannot run with a profile it is not updating.
        warnings.simplefilter("always")
        if hasattr(pd.errors,"ChainedAssignmentError"):
            warnings.simplefilter("error",pd.errors.ChainedAssignmentError)
        model.run()
    # CLASS4GL rewrites the free-tropospheric profile when it is steeper than gammatheta_lower_limit, and
    # disables entrainment when the inversion would collapse. Both change what the run represents, so count them.
    notes = {}
    for w in caught:
        text = str(w.message)
        for key, probe in (("profile_too_steep","Temperature profile was too steep"),
                           ("entrainment_disabled","entrainment"),
                           ("timestep_limited","limiting the timestep")):
            if probe in text:
                notes[key] = notes.get(key, 0) + 1
                break
        else:
            notes.setdefault("other", []).append(text[:160]) if isinstance(notes.get("other"), list) else notes.update(other=[text[:160]])
    if x.sw_ap and not (getattr(model,"sw_ap",False) and hasattr(model,"air_ap")):
        raise ValueError("CLASS core did not activate the air-profile mode")
    o=model.out
    keys=["time","h","H","LE","G","Q","T2m","wg","L","ustar","thetasurf","wtheta"]
    out=pd.DataFrame({k:getattr(o,k) for k in keys})
    # Tile partition of LE, when the pinned core exports it (vegetation, bare soil, wet leaves).
    for k in TILES:
        if hasattr(o,k):
            out[k]=getattr(o,k)
    if len(out)!=480 or not np.isfinite(out[keys]).all().all() or (out.h<=0).any() or (out.ustar<=0).any():
        raise ValueError("Incomplete or invalid CLASS trajectory")
    if (out.Q-out.G-out.H-out.LE).abs().max()>=1.e-5:
        raise ValueError("G1 failed")
    # Separate testable height operator. Use the diagnostic heat flux consistent with
    # the core's surface-layer calculation, retrieved by inverting its own 2 m relation.
    eff_z=15.-(2/3)*8.7
    def shape(z):
        return np.log(z/x.z0h)-np.array([core.psih(z/L)-core.psih(x.z0h/L) for L in out.L])
    theta15=out.thetasurf+(out.T2m-out.thetasurf)*shape(eff_z)/shape(2.)
    # CLASS theta is referenced to the surface pressure Ps (here the station pressure).
    p15=x.Ps*np.exp(-G*15/(RD*theta15))
    out["T15_K"]=theta15*(p15/x.Ps)**KAPPA
    out.loc[0.1*out.h<eff_z,"T15_K"]=np.nan
    inputs={k:v for k,v in vars(x).items() if k!="air_ap"}
    inputs["numerical_notes"]=notes
    if x.sw_ap:
        inputs["air_ap_sha256"]=hashlib.sha256(pd.util.hash_pandas_object(profile,index=True).values.tobytes()).hexdigest()
    return out,inputs


def afternoon(d,bins,columns,case_time=CASE_TIME):
    d=d.copy()
    d.index=pd.date_range(case_time,periods=len(d),freq="min")
    hh=d[columns].resample("30min").mean()
    hh=hh.where(d[columns].resample("30min").count().eq(30))
    hh=hh.rename(columns=lambda k:"model_"+k).join(bins[["TA_F_MDS","H_F_MDS","LE_F_MDS","SW_IN_F_MDS"]])
    return hh[(hh.index.hour>=11)&(hh.index.hour<16)&hh.SW_IN_F_MDS.ge(100)]


def paired(control,reference,tiles):
    """Control minus reference on half-hours where both members and the observation exist."""
    metrics={}
    for key,obs in [("T15_K","TA_F_MDS"),("H","H_F_MDS"),("LE","LE_F_MDS"),*[(t,"LE_F_MDS") for t in tiles]]:
        common=pd.concat([control["model_"+key].rename("c"),reference["model_"+key].rename("r"),control[obs]],axis=1).dropna()
        metrics[key]=dict(matched_slots=len(common),
                          control_minus_reference=float((common.c-common.r).mean()) if len(common)>=6 else None)
    return metrics


def skill(control):
    """Unadjudicated control-versus-tower diagnostics. Not a G4 or G5 verdict."""
    out={}
    for key,obs,offset in [("T15_K","TA_F_MDS",273.15),("H","H_F_MDS",0.),("LE","LE_F_MDS",0.)]:
        c=control[["model_"+key,obs]].dropna()
        err=c["model_"+key]-(c[obs]+offset)
        out[key]=dict(matched_slots=len(c),bias=float(err.mean()) if len(c) else None,
                      rmse=float(np.sqrt((err**2).mean())) if len(c) else None,
                      correlation=float(c["model_"+key].corr(c[obs])) if len(c)>2 else None)
    return out


def grid(config):
    g=config["grid"]
    for wwilt in g["wwilt"]:
        for wfc in g["wfc"]:
            for wsat in g["wsat"]:
                if 0<=wwilt<wfc<wsat:
                    yield dict(wwilt=wwilt,wfc=wfc,wsat=wsat)


def profile_files(profiles, day):
    """ERA5 files holding this event day: the pilot pair for 13 July, else its monthly batch."""
    day=pd.Timestamp(day).normalize()
    if day==PILOT:
        return [profiles/f"pilot_{k}.nc" for k in ["pressure","single"]], pd.DatetimeIndex([PILOT])
    cal=pd.DatetimeIndex(pd.read_csv(ROOT/"results/calendar.csv").iloc[:,0])
    month=cal[(cal.to_period("M")==day.to_period("M")) & (cal!=PILOT)]
    if day not in month:
        raise ValueError(f"{day.date()} is not a soil-complete calendar day")
    label=str(day.to_period("M"))
    return [profiles/f"{label}_{k}.nc" for k in ["pressure","single"]], month


def run(package,archive,profiles,destination,fixture=False,sweep_file=SWEEP,mode="profile",day=PILOT):
    day=pd.Timestamp(day).normalize()
    case_time=day+pd.Timedelta(hours=8)
    files,days=profile_files(profiles,day)
    init,bins=tower(archive,case_time)
    atmosphere,profile,atmos_diag=initialize(above_ground(point(files[0],"pressure",days),point(files[1],"single",days)),
                                             init.PA_Pa,mode,case_time)
    soil_file=ROOT/"results/morning_soil.csv"
    config=json.loads(Path(sweep_file).read_text())
    soil,expected=states(soil_file,wsat=config["baseline"]["wsat"],day=day)
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    rows=[]
    baseline_card=None
    with TemporaryDirectory(dir=destination.parent) as tmp:
        outdir=Path(tmp)/"pair"
        (outdir/"trajectories").mkdir(parents=True)
        for params in grid(config):
            tag=f"wwilt{params['wwilt']:.3f}_wfc{params['wfc']:.3f}"
            runs,inputs,hh={},{},{}
            for name,state in soil.items():
                runs[name],inputs[name]=simulate(package,atmosphere,init,bins,state,params,profile,day)
                runs[name].to_csv(outdir/"trajectories"/f"{tag}_{name}.csv",index=False)
            tiles=[t for t in TILES if t in runs["control"]]
            columns=["T15_K","H","LE",*tiles]
            for name,d in runs.items():
                hh[name]=afternoon(d,bins,columns,case_time)
            control_skill=skill(hh["control"])
            for variant,changed in expected.items():
                diff={k for k in inputs["control"] if inputs["control"][k]!=inputs[variant][k]}
                if diff!=changed:
                    raise ValueError(f"Unexpected paired inputs for {variant}: {diff}")
                metrics=paired(hh["control"],hh[variant],tiles)
                row=dict(**params,variant=variant,
                         control_wg_minus_wwilt=soil["control"]["wg"]-params["wwilt"],
                         control_w2_minus_wwilt=soil["control"]["w2"]-params["wwilt"],
                         reference_wg=soil[variant]["wg"],reference_w2=soil[variant]["w2"])
                for k,m in metrics.items():
                    row[f"d{k}"]=m["control_minus_reference"]
                    row[f"n_{k}"]=m["matched_slots"]
                for k,m in control_skill.items():
                    row[f"control_{k}_bias"]=m["bias"]
                    row[f"control_{k}_rmse"]=m["rmse"]
                rows.append(row)
            is_baseline=all(params[k]==config["baseline"][k] for k in ("wwilt","wfc","wsat"))
            if is_baseline:
                baseline_card=dict(parameters=params,
                    exploratory_paired_metrics={v:paired(hh["control"],hh[v],tiles) for v in expected},
                    control_skill_diagnostics=control_skill,config=inputs["control"])
                for name in ["control","full"]:
                    hh[name].to_csv(outdir/f"baseline_{name}_afternoon.csv")
        if profile is not None:
            profile.to_csv(outdir/"initial_air_profile.csv",index=False)
        if baseline_card is None:
            raise ValueError("Sweep grid does not contain the preregistered baseline")
        table=pd.DataFrame(rows)
        table.to_csv(outdir/"sweep.csv",index=False)
        stability={}
        for variant,g in table.groupby("variant"):
            stability[variant]={}
            for k in ["dT15_K","dH","dLE"]:
                v=g[k].dropna()
                stability[variant][k]=dict(n_parameter_sets=len(v),
                    min=float(v.min()) if len(v) else None,max=float(v.max()) if len(v) else None,
                    sign_stable=bool(len(v)==len(g) and ((v>0).all() or (v<0).all())))
        code={p.name:digest(p) for p in [Path(__file__).resolve(),ROOT/"fetch_profiles.py",Path(sweep_file)]}
        card=dict(event_day=str(day.date()),status="synthetic_atmosphere_engineering_test" if fixture else "exploratory_unverified_event_pair",
                  atmospheric_initialization=atmosphere,atmosphere_setup=dict(atmos_diag,station_pressure_column=init.attrs["PA_source"]),soil=soil,changed_inputs={k:sorted(v) for k,v in expected.items()},
                  preregistered_baseline=baseline_card,
                  numerical_notes=dict(baseline_control=baseline_card["config"].get("numerical_notes"),
                      note="CLASS4GL counts: profile_too_steep = timesteps where it averaged away part of the ERA5 "
                           "free-tropospheric profile (its gammatheta floor); entrainment_disabled / timestep_limited "
                           "= timesteps where the inversion would have collapsed. Non-zero counts mean the run no "
                           "longer carries the full initial profile."),
                  sweep=dict(config=config,n_parameter_sets=int(table[["wwilt","wfc","wsat"]].drop_duplicates().shape[0]),
                             sign_and_range=stability,table="sweep.csv"),
                  forcing_sha256={p.name:digest(p) for p in [*files,archive,soil_file]},
                  code_sha256=code,
                  core_sha256=digest(package/"vendor/class4gl/class4gl/model.py"),
                  interpretation="Daily reset excludes atmospheric carry-over except through the ERA5 morning column. Prescribed w2 represents only the sampled 10-30 cm interval. "
                                 "The parameter grid is an exploratory placeholder, not the G8 adjudication range. "
                                 "Height operator and hydraulic parameters require validation. G2 and G4-G8 have not been adjudicated.")
        (outdir/"run_card.json").write_text(json.dumps(card,indent=2,allow_nan=False))
        outdir.rename(destination)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ["package","archive","profiles","destination"]:
        p.add_argument(arg,type=Path)
    p.add_argument("--sweep",type=Path,default=SWEEP)
    p.add_argument("--day",default=str(PILOT.date()),help="event day (UTC date), default 2022-07-13")
    p.add_argument("--atmosphere",choices=["profile","fit"],default="profile",
                   help="profile: CLASS4GL sw_ap with the full ERA5 column (default); fit: single three-level lapse rate")
    a=p.parse_args()
    run(a.package,a.archive,a.profiles,a.destination,sweep_file=a.sweep,mode=a.atmosphere,day=a.day)
