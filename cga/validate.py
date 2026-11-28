"""Deterministic spec validator. Returns (errors, resolution). No LLM.

errors: list of human-readable problems; the planner gets them back verbatim and may revise (max 2 retries).
resolution: for a valid "plan", the days the executor will run and every excluded day with its reasons.
The planner never chooses days; they are resolved here from the window.
"""
from datetime import date

from . import spec as S
from .tools import SITES, Tools


def _enum(errors, name, value, allowed, nullable=False):
    if value is None and nullable:
        return
    if value not in allowed:
        errors.append(f"{name}: {value!r} is not one of {list(allowed)}")


def _subset(errors, name, values, allowed, required=None):
    if not isinstance(values, list) or len(set(values)) != len(values):
        errors.append(f"{name}: must be a list without duplicates")
        return
    bad = [v for v in values if v not in allowed]
    if bad:
        errors.append(f"{name}: unknown values {bad}")
    if required is not None and set(values) != set(required):
        errors.append(f"{name}: must be exactly {list(required)} (frozen protocol); got {values}")


def validate(spec: S.ExperimentSpec, tools: Tools):
    e = []
    _enum(e, "status", spec.status, S.STATUS)
    if not spec.question or not isinstance(spec.question, str):
        e.append("question: required")
    if spec.status in ("out_of_scope", "insufficient_data"):
        if not spec.refusal_reason:
            e.append(f"refusal_reason: required when status is {spec.status}")
        return e, None
    if spec.refusal_reason:
        e.append("refusal_reason: must be empty when status is 'plan'")

    _enum(e, "question_type", spec.question_type, S.QUESTION_TYPES)
    _enum(e, "event_definition", spec.event_definition, S.EVENT_DEFINITIONS)
    _enum(e, "engine", spec.engine, S.ENGINES)
    _enum(e, "control", spec.control, S.CONTROLS)
    _enum(e, "intervention", spec.intervention, S.INTERVENTIONS)
    _enum(e, "sign_convention", spec.sign_convention, S.SIGNS)
    _enum(e, "interpretation", spec.interpretation, S.INTERPRETATIONS)
    _subset(e, "layers", spec.layers, S.LAYERS)
    if isinstance(spec.layers, list) and not spec.layers:
        e.append("layers: at least one layer must be perturbed")
    _subset(e, "variants", spec.variants, S.VARIANTS)
    _subset(e, "invariants", spec.invariants, S.INVARIANTS, required=S.INVARIANTS)
    _subset(e, "targets", spec.targets, S.TARGETS)
    _subset(e, "gates", spec.gates, S.GATES, required=S.GATES)
    if spec.atmosphere_same_day is not True:
        e.append("atmosphere_same_day: must be true; a profile from another day or year cannot initialise a verified estimate")

    site = tools.resolve_site(spec.site) if spec.site else None
    if site is None:
        e.append(f"site: {spec.site!r} is not a known site {list(SITES)}")
    elif site != spec.site:
        e.append(f"site: use the site ID {site!r}, not {spec.site!r}")
    elif not SITES[site]["supported"]:
        e.append(f"site: {site} is not supported by the executor ({SITES[site].get('note')}); return status 'insufficient_data'")
    if spec.paired_site is not None:
        p = tools.resolve_site(spec.paired_site)
        if p is None or p != spec.paired_site:
            e.append(f"paired_site: {spec.paired_site!r} is not a site ID")
        elif p == spec.site:
            e.append("paired_site: must differ from site")

    resolution = None
    try:
        first, last = spec.window_dates()
    except (TypeError, ValueError):
        e.append("window: must be [first, last] ISO dates")
        return e, None
    if spec.event_definition == "regional_external":
        ids = {x["id"]: x for x in tools.regional_events()}
        if spec.event_source not in ids:
            e.append(f"event_source: a regional_external window must cite a registry event {list(ids)}")
        elif [first.isoformat(), last.isoformat()] != ids[spec.event_source]["window"]:
            e.append(f"window: must equal the cited event window {ids[spec.event_source]['window']}")
    if spec.event_definition == "tower_percentile" and spec.event_source != "tower_audit":
        e.append("event_source: must be 'tower_audit' for tower_percentile events")
    if site and SITES[site]["supported"]:
        y0, y1 = SITES[site]["years"]
        if not (y0 <= first.year <= y1 and y0 <= last.year <= y1):
            e.append(f"window: outside the {site} record {y0}-{y1}; future or unrecorded periods cannot be run")
        elif not e:
            r = tools.check_eligibility(site, first.isoformat(), last.isoformat())
            if "error" in r:
                e.append(f"window: {r['error']}")
            elif not r["eligible_days"]:
                e.append("window: no eligible day; return status 'insufficient_data' with the reasons")
                resolution = r
            else:
                resolution = dict(site=site, days=r["eligible_days"],
                                  excluded={d: v["reasons"] for d, v in r["days"].items() if not v["eligible"]})
    return e, resolution
