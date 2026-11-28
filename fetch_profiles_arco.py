"""Extract the ERA5 fields of fetch_profiles.py from the public ARCO-ERA5 Zarr store, without the CDS queue.

Source: Google Cloud public dataset ARCO-ERA5 (Carver & Merose 2023), store
gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3, read anonymously
over HTTPS. It holds the hourly 0.25 degree ERA5 reanalysis on 37 pressure levels plus the
single-level fields, converted from ECMWF's archive. Each chunk is one hour of one variable on
the full global grid (about 85 MB for a pressure-level field, 2.4 MB for a surface field), so a
point extraction downloads the whole chunk and keeps the 3 x 3 cells of the CDS request area.

The files written here have the names, dimensions, coordinates and unit strings that
fetch_profiles.point() validates, so pilot_pair.py and check_eligibility.py read them unchanged.
A manifest records the chunk keys, byte counts and SHA-256 of every downloaded chunk.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import time
import urllib.request

import numcodecs
import numpy as np
import pandas as pd
import xarray as xr

from fetch_profiles import FIELDS, HOURS, LEVELS, PILOT, UNITS, above_ground, batches, point

STORE = "https://storage.googleapis.com/gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"
ARCO = {"pressure": {"t": "temperature", "q": "specific_humidity", "z": "geopotential",
                     "u": "u_component_of_wind", "v": "v_component_of_wind", "w": "vertical_velocity"},
        "single": {"sp": "surface_pressure", "t2m": "2m_temperature", "d2m": "2m_dewpoint_temperature",
                   "blh": "boundary_layer_height", "z": "geopotential_at_surface"}}
LATS = [40.25, 40.0, 39.75]          # same 3 x 3 cells as the CDS request area
LONS = [-6.0, -5.75, -5.5]
EPOCH = pd.Timestamp("1900-01-01")


def get(url, tries=4):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt)


class Store:
    def __init__(self, cache=None):
        self.meta = {}
        self.cache = Path(cache) if cache else None
        if self.cache:
            self.cache.mkdir(parents=True, exist_ok=True)
        lat = self.coordinate("latitude")
        lon = self.coordinate("longitude")
        level = self.coordinate("level").tolist()
        self.iy = [int(np.flatnonzero(np.isclose(lat, y))[0]) for y in LATS]
        self.ix = [int(np.flatnonzero(np.isclose(lon, x % 360))[0]) for x in LONS]
        self.iz = [level.index(p) for p in LEVELS]

    def array_meta(self, var):
        if var not in self.meta:
            self.meta[var] = json.loads(get(f"{STORE}/{var}/.zarray"))
        return self.meta[var]

    def decode(self, var, key):
        m = self.array_meta(var)
        raw = get(f"{STORE}/{var}/{key}")
        data = np.frombuffer(numcodecs.get_codec(m["compressor"]).decode(raw), dtype=m["dtype"])
        return data.reshape(m["chunks"]), dict(key=f"{var}/{key}", bytes=len(raw),
                                              sha256=hashlib.sha256(raw).hexdigest())

    def coordinate(self, var):
        return self.decode(var, "0")[0]

    def index(self, stamp):
        i = int((stamp - EPOCH) / pd.Timedelta(hours=1))
        m = self.array_meta("time")
        n = m["chunks"][0]
        times, _ = self.decode("time", str(i // n))
        if EPOCH + pd.Timedelta(hours=int(times[i % n])) != stamp:
            raise ValueError(f"ARCO time index mismatch at {stamp}")
        return i

    def cells(self, kind, var, stamp, i):
        # Resumable: each 3 x 3 cut and its chunk record are cached, so an interrupted month restarts where it stopped.
        if self.cache:
            npy, rec = self.cache / f"{var}__{i}.npy", self.cache / f"{var}__{i}.json"
            if rec.exists():
                return np.load(npy), json.loads(rec.read_text())
        cut, record = self._cells(kind, var, i)
        if self.cache:
            tmp = self.cache / f"{var}__{i}.tmp.npy"
            np.save(tmp, cut)
            tmp.replace(npy)
            rec.with_suffix(".tmp").write_text(json.dumps(record))
            rec.with_suffix(".tmp").replace(rec)
        return cut, record

    def _cells(self, kind, var, i):
        if kind == "pressure":
            block, record = self.decode(var, f"{i}.0.0.0")
            cut = block[0][np.ix_(self.iz, self.iy, self.ix)]
        else:
            block, record = self.decode(var, f"{i}.0.0")
            cut = block[0][np.ix_(self.iy, self.ix)]
        return np.array(cut, dtype="float32"), record


def extract(store, days, kind, hours, workers):
    stamps = [d + pd.Timedelta(hours=h) for d in days for h in hours]
    index = {s: store.index(s) for s in stamps}
    jobs = [(name, var, s) for name, var in ARCO[kind].items() for s in stamps]
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(lambda j: store.cells(kind, j[1], j[2], index[j[2]]), jobs))
    coords = dict(valid_time=pd.DatetimeIndex(stamps), latitude=LATS, longitude=LONS)
    dims = ("valid_time", "latitude", "longitude")
    if kind == "pressure":
        coords["pressure_level"] = LEVELS
        dims = ("valid_time", "pressure_level", "latitude", "longitude")
    ds = xr.Dataset(coords=coords)
    manifest = []
    for name in ARCO[kind]:
        stack = [results[k][0] for k, j in enumerate(jobs) if j[0] == name]
        manifest += [results[k][1] for k, j in enumerate(jobs) if j[0] == name]
        ds[name] = (dims, np.stack(stack), dict(units=UNITS[name], source=f"ARCO-ERA5 {ARCO[kind][name]}"))
    ds.attrs.update(source=STORE, note="Point extraction of ERA5 from ARCO-ERA5; same grid cells as the CDS request area.")
    return ds, manifest


def write(store, directory, label, days, kind, hours, workers):
    path = directory / f"{label}_{kind}.nc"
    if path.exists():
        return point(path, kind, days, hours)
    ds, manifest = extract(store, days, kind, hours, workers)
    tmp = path.with_suffix(".partial.nc")
    ds.to_netcdf(tmp)
    data = point(tmp, kind, days, hours)
    tmp.replace(path)
    (directory / f"{label}_{kind}.manifest.json").write_text(json.dumps(
        dict(store=STORE, hours_utc=list(hours), chunks=manifest), indent=1))
    return data


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--calendar", type=Path, default=Path(__file__).parent / "results/calendar.csv")
    p.add_argument("--pilot-only", action="store_true")
    p.add_argument("--hours", type=int, nargs="+", default=HOURS,
                   help="UTC hours per day. Default 6 7 8 9 follows the amendment; 8 alone needs a quarter of the transfer.")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--cache", type=Path, default=None, help="Directory for resumable per-chunk cuts (a few kB each).")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    store = Store(a.cache)
    for label, days in batches(a.calendar):
        started = time.time()
        pl = write(store, a.out, label, days, "pressure", a.hours, a.workers)
        sl = write(store, a.out, label, days, "single", a.hours, a.workers)
        merged = above_ground(pl, sl)
        tmp = a.out / f"{label}_above_ground.partial.nc"
        merged.to_netcdf(tmp)
        tmp.replace(a.out / f"{label}_above_ground.nc")
        print(f"{label}: {len(days)} days, {time.time() - started:.0f} s", flush=True)
        if a.pilot_only:
            break
