"""Deterministic lookup tools exposed to the planner (and used by the validator).

Each tool returns plain JSON-serialisable data. Eligibility reuses the pipeline's own functions
(score_g6 for soil and reference, pilot_pair for ERA5 files and radiation), so "eligible" means
"the executor will accept this day", not a second opinion.
"""
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import score_g6  # noqa: E402
import pilot_pair  # noqa: E402
from fetch_profiles import point  # noqa: E402

SITES = yaml.safe_load((ROOT / "configs/sites.yaml").read_text())
EVENTS = yaml.safe_load((ROOT / "configs/events.yaml").read_text())
MIN_YEARS = int(float((ROOT / "configs/gates.yaml").read_text().split("prior_min_years:")[1].split(",")[0]))


class Tools:
    """Bound to one tower archive directory and one profiles directory."""

    def __init__(self, archive_dir, profiles=ROOT / "profiles"):
        self.archive_dir = Path(archive_dir)
        self.profiles = Path(profiles)

    # ---- registry -------------------------------------------------------------------------------
    def list_sites(self):
        return [dict(site=k, name=v["name"], supported=v["supported"], years=v["years"]) for k, v in SITES.items()]

    def site_info(self, site):
        site = self.resolve_site(site)
        if site is None:
            return dict(error="unknown site", known=list(SITES))
        return dict(site=site, **SITES[site])

    def resolve_site(self, name):
        if name in SITES:
            return name
        low = str(name).lower()
        for k, v in SITES.items():
            if low in (a.lower() for a in v.get("aliases", [])):
                return k
        return None

    def regional_events(self, site=None, year=None):
        out = []
        for e in EVENTS:
            if site and self.resolve_site(site) not in e["sites"]:
                continue
            if year and not str(e["window"][0]).startswith(str(year)):
                continue
            out.append(dict(e, window=[str(e["window"][0]), str(e["window"][1])]))
        return out

    # ---- data -----------------------------------------------------------------------------------
    def archive(self, site):
        name = SITES.get(site, {}).get("archive")
        if not name:
            return None
        path = self.archive_dir / name
        return path if path.exists() else None

    def detect_event(self, site, year):
        """Tower-local heat runs (event_audit.py rule: >= 3 days above the prior-JJA 90th percentile of Tmax)."""
        import event_audit
        site = self.resolve_site(site)
        if site != "ES-LM2" or self.archive(site) is None:
            return dict(error="tower event audit available for ES-LM2 only")
        try:
            a = event_audit.audit(self.archive(site), int(year))
        except ValueError as e:
            return dict(error=str(e))
        return dict(site=site, year=int(year), threshold_C=a["threshold_C"],
                    events=[{k: e[k] for k in ("start", "end", "confirmed_start", "confirmed_end", "peak_C")} for e in a["events"]])

    def check_eligibility(self, site, first, last):
        """Per-day verdict for every day in [first, last]: eligible, or the reasons it is not."""
        site = self.resolve_site(site)
        if site is None:
            return dict(error="unknown site")
        if not SITES[site]["supported"]:
            return dict(site=site, supported=False, reason=SITES[site].get("note"), days={})
        path = self.archive(site)
        if path is None:
            return dict(site=site, error="tower archive not available")
        a, b = date.fromisoformat(str(first)), date.fromisoformat(str(last))
        if b < a or (b - a).days > 31:
            return dict(site=site, error="window must be 1-32 days, first <= last")
        tower = _tower_fields(str(path))
        daily, _ = _mornings(str(path))
        rng = np.random.default_rng(score_g6.SEED)
        days = {}
        d = a
        while d <= b:
            reasons = []
            ts = pd.Timestamp(d)
            if ts not in daily.index or not np.isfinite(daily.loc[ts].to_numpy()).all():
                reasons.append("incomplete_measured_morning_soil")
            elif not score_g6.day_contrast(daily, ts, MIN_YEARS, rng)["resolved"]:
                reasons.append(f"fewer_than_{MIN_YEARS}_common_reference_years")
            try:
                files, batch = pilot_pair.profile_files(self.profiles, ts)
                if not all(f.exists() for f in files):
                    raise ValueError
                point(files[0], "pressure", batch)
            except (ValueError, KeyError, FileNotFoundError):
                reasons.append("no_validated_event_day_ERA5_profile")
            case = ts + pd.Timedelta(hours=8)
            rad = tower.reindex(pd.date_range(case, periods=16, freq="30min"))
            if not np.isfinite(rad[["SW_IN_F_MDS", "LW_IN_F_MDS"]]).all().all():
                reasons.append("gap_filled_radiation_08-16_UTC")
            pa = tower.PA_F.get(case - pd.Timedelta(minutes=30), np.nan)
            if not 80. < pa < 105.:
                reasons.append("no_station_pressure_at_initialisation")
            days[d.isoformat()] = dict(eligible=not reasons, reasons=reasons)
            d += timedelta(days=1)
        return dict(site=site, supported=True, days=days,
                    eligible_days=[k for k, v in days.items() if v["eligible"]])


@lru_cache(maxsize=2)
def _mornings(path):
    return score_g6.mornings(Path(path))


@lru_cache(maxsize=2)
def _tower_fields(path):
    cols = ["SW_IN_F_MDS", "LW_IN_F_MDS", "PA_F"]
    with ZipFile(path) as z:
        name, = [n for n in z.namelist() if "_FLUXNET_FLUXMET_HH_" in n]
        x = pd.read_csv(z.open(name), usecols=["TIMESTAMP_START", *cols, *(c + "_QC" for c in cols)], na_values=-9999)
    x.index = pd.to_datetime(x.TIMESTAMP_START.astype(str), format="%Y%m%d%H%M") - pd.Timedelta(hours=1)   # to UTC
    for c in cols:
        x[c] = x[c].where(x[c + "_QC"].eq(0))
    return x[cols]


# Descriptions for LLM tool use (shared by the Claude and Ollama backends).
TOOL_SCHEMAS = [
    dict(name="list_sites", description="List the tower sites the system knows, and whether the executor supports them.",
         input_schema={"type": "object", "properties": {}}),
    dict(name="site_info", description="Metadata for one site. Accepts site IDs or place names such as 'Majadas'.",
         input_schema={"type": "object", "properties": {"site": {"type": "string"}}, "required": ["site"]}),
    dict(name="regional_events", description="Externally documented regional heat events (with sources) for a site and/or year. Use their window as the experiment window.",
         input_schema={"type": "object", "properties": {"site": {"type": "string"}, "year": {"type": "integer"}}}),
    dict(name="detect_event", description="Tower-local heat runs for a site and year (>= 3 days above the prior-summer 90th percentile of daily Tmax).",
         input_schema={"type": "object", "properties": {"site": {"type": "string"}, "year": {"type": "integer"}}, "required": ["site", "year"]}),
    dict(name="check_eligibility", description="For each day in a window, whether all required inputs exist (measured soil, reference years, event-day ERA5, measured radiation, station pressure), with reasons.",
         input_schema={"type": "object", "properties": {"site": {"type": "string"}, "first": {"type": "string", "format": "date"},
                                                        "last": {"type": "string", "format": "date"}}, "required": ["site", "first", "last"]}),
]
