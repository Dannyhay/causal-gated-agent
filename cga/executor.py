"""Turn a validated spec into the existing pipeline commands, and run them. Deterministic, no LLM."""
import subprocess
import sys
from pathlib import Path

from .tools import ROOT

REASON_TEXT = {
    "incomplete_measured_morning_soil": "the morning soil profile is not fully measured",
    "fewer_than_3_common_reference_years": "fewer than three common reference years exist",
    "no_validated_event_day_ERA5_profile": "no validated ERA5 profile exists for that morning",
    "gap_filled_radiation_08-16_UTC": "some afternoon radiation half-hours are gap-filled, and the pilot requires measured radiation",
    "no_station_pressure_at_initialisation": "station pressure is missing at initialisation",
}


def paired_archives(archive_dir):
    """The two archives the paired-flux diagnostic needs, or None if either is missing."""
    if archive_dir is None:
        return None
    d = Path(archive_dir)
    found = {s: list(d.glob(f"*_{s}_*.zip")) for s in ("ES-LM1", "ES-LM2")}
    return d if all(found.values()) else None


def commands(spec, resolution, package, archive, out, python=sys.executable, archive_dir=None):
    """argv lists, in order: one pilot run per eligible day, the paired-flux diagnostic when a paired
    site is specified and both archives exist, G6, then the pooled gates.

    The paired diagnostic is exploratory (configs/gates.yaml: "no causal identification from
    treatments"); it writes its own tables and takes no part in the decision."""
    if spec.status != "plan" or not resolution or not resolution.get("days"):
        raise ValueError("Only a valid plan with eligible days can be executed")
    out = Path(out)
    runs, cmds = [], []
    for day in resolution["days"]:
        d = out / f"{resolution['site']}_{day.replace('-', '')}"
        runs.append(d)
        cmds.append([python, str(ROOT / "pilot_pair.py"), str(package), str(archive), str(ROOT / "profiles"), str(d), "--day", day])
    if spec.paired_site:
        d = paired_archives(archive_dir)
        if d is not None:
            cmds.append([python, str(ROOT / "paired_towers.py"), str(d), str(out / "paired_diagnostic")])
    g6 = out / "g6.json"
    cmds.append([python, str(ROOT / "score_g6.py"), str(archive), str(g6), "--days", *resolution["days"]])
    score = [python, str(ROOT / "score_gates.py"), *map(str, runs), "--archive", str(archive), "--g6", str(g6), "--out", str(out / "score")]
    for day, reasons in sorted(resolution.get("excluded", {}).items()):
        score += ["--exclude", f"{day}=" + "; ".join(REASON_TEXT.get(r, r) for r in reasons)]
    cmds.append(score)
    return cmds


def run(cmds, skip_existing=True):
    for c in cmds:
        if skip_existing and "pilot_pair.py" in c[1] and Path(c[5]).exists():
            continue
        subprocess.run(c, check=True)
