"""Produce an auditable preflight for every planned tower-day."""
import argparse
import hashlib
from pathlib import Path

import pandas as pd

from fetch_profiles import above_ground, batches, point


def cards(soil_path, profile_dir):
    frame = pd.read_csv(soil_path)
    rows = []
    valid = {}
    for label,days in batches(Path(__file__).parent/"results/calendar.csv"):
        paths = [profile_dir/f"{label}_{kind}.nc" for kind in ["pressure","single"]]
        if all(path.exists() for path in paths):
            above_ground(point(paths[0],"pressure",days),point(paths[1],"single",days))
            digests = "|".join(hashlib.sha256(path.read_bytes()).hexdigest() for path in paths)
            valid.update({str(day.date()):digests for day in days})
    for (site,date), group in frame.groupby(["site","day"]):
        reasons = []
        if date not in valid:
            reasons.append("missing_event_year_ERA5_profile")
        if not group.obs_m3_m3.notna().all():
            reasons.append("incomplete_measured_soil_profile")
        if not group.reference_m3_m3.notna().all():
            reasons.append("incomplete_common_year_reference")
        rows.append(dict(site=site, day=date, measured_depths=group.obs_m3_m3.count(),
                         reference_depths=group.reference_m3_m3.count(),
                         profile_sha256=valid.get(date), preflight="blocked" if reasons else "inputs_present",
                         reasons="|".join(reasons)))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("soil",type=Path)
    p.add_argument("profiles",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    cards(args.soil,args.profiles).to_csv(args.out,index=False)
