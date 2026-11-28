"""Field-by-field comparison of a spec with a reference spec (exact categorical agreement)."""
from .spec import GRADED, ExperimentSpec

UNORDERED = {"layers", "invariants", "targets", "gates"}


def grade(spec: ExperimentSpec, reference: ExperimentSpec):
    fields = {}
    for f in GRADED:
        a, b = getattr(spec, f), getattr(reference, f)
        if f in UNORDERED and isinstance(a, list) and isinstance(b, list):
            fields[f] = set(a) == set(b)
        else:
            fields[f] = a == b
    return dict(fraction_matched=sum(fields.values()) / len(fields), fields=fields,
                mismatched=[k for k, v in fields.items() if not v])
