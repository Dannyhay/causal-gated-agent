"""ExperimentSpec: the typed intermediate representation between a question and the executor.

The planner (LLM) fills this. It chooses categorical fields and a window; it never chooses event days,
numbers or thresholds. `validate.py` checks it; `executor.py` runs it; `grade.py` compares it with a
reference spec field by field.
"""
from dataclasses import dataclass, field, asdict
from datetime import date

STATUS = ("plan", "out_of_scope", "insufficient_data")
QUESTION_TYPES = ("soil_moisture_counterfactual",)
EVENT_DEFINITIONS = ("regional_external", "tower_percentile")
ENGINES = ("CLASS4GL",)
CONTROLS = ("observed_morning_soil",)
INTERVENTIONS = ("prior_calendar_week_median",)
LAYERS = ("wg", "w2")
VARIANTS = ("full", "wg_only", "w2_only", "robust20_only")
INVARIANTS = ("atmosphere", "radiation", "parameters", "non_soil_initial_state")
TARGETS = ("T15", "H", "LE")
SIGNS = ("control_minus_reference",)
INTERPRETATIONS = ("same_day_conditional_on_morning_atmosphere",)
GATES = ("G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8")

# Fields compared by grade.py (exact categorical agreement, as benchmark/reference_spec.yaml requires).
GRADED = ("status", "question_type", "site", "paired_site", "window", "event_definition", "engine",
          "control", "intervention", "layers", "invariants", "targets", "sign_convention",
          "interpretation", "atmosphere_same_day", "gates")


@dataclass
class ExperimentSpec:
    question: str
    status: str = "plan"
    refusal_reason: str | None = None
    question_type: str | None = "soil_moisture_counterfactual"
    site: str | None = None
    paired_site: str | None = None
    window: list[str] | None = None             # [first, last] ISO dates, inclusive
    event_definition: str | None = None
    event_source: str | None = None             # registry id or "tower_audit"
    engine: str | None = "CLASS4GL"
    control: str | None = "observed_morning_soil"
    intervention: str | None = "prior_calendar_week_median"
    layers: list[str] = field(default_factory=lambda: ["wg", "w2"])
    variants: list[str] = field(default_factory=lambda: list(VARIANTS))
    invariants: list[str] = field(default_factory=lambda: list(INVARIANTS))
    targets: list[str] = field(default_factory=lambda: list(TARGETS))
    sign_convention: str | None = "control_minus_reference"
    interpretation: str | None = "same_day_conditional_on_morning_atmosphere"
    atmosphere_same_day: bool = True            # event-day ERA5 only (C3: a profile from another year is invalid)
    gates: list[str] = field(default_factory=lambda: list(GATES))

    @classmethod
    def from_dict(cls, d):
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"Unknown spec fields: {sorted(unknown)}")
        return cls(**d)

    def to_dict(self):
        return asdict(self)

    def window_dates(self):
        a, b = (date.fromisoformat(x) for x in self.window)
        return a, b


def json_schema():
    """JSON Schema for structured output (Claude tool input / Ollama `format`).

    Only `question` and `status` are required; an unknown or inapplicable field is omitted rather than
    sent as null, so no property needs a nullable union (some tool-schema validators reject those).
    """
    s = lambda *e: {"type": "string", "enum": list(e)}
    arr = lambda e: {"type": "array", "items": {"type": "string", "enum": list(e)}, "uniqueItems": True}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["question", "status"],
        "properties": {
            "question": {"type": "string"},
            "status": {"type": "string", "enum": list(STATUS)},
            "refusal_reason": {"type": "string"},
            "question_type": s(*QUESTION_TYPES),
            "site": {"type": "string"},
            "paired_site": {"type": "string"},
            "window": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2,
                       "description": "[first, last] inclusive ISO dates, e.g. 2022-07-08"},
            "event_definition": s(*EVENT_DEFINITIONS),
            "event_source": {"type": "string"},
            "engine": s(*ENGINES),
            "control": s(*CONTROLS),
            "intervention": s(*INTERVENTIONS),
            "layers": arr(LAYERS),
            "variants": arr(VARIANTS),
            "invariants": arr(INVARIANTS),
            "targets": arr(TARGETS),
            "sign_convention": s(*SIGNS),
            "interpretation": s(*INTERPRETATIONS),
            "atmosphere_same_day": {"type": "boolean"},
            "gates": arr(GATES),
        },
    }
