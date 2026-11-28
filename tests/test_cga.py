"""Tests for cga (spec, validator, executor, grading). Run: python -m unittest discover tests

Unit tests use a stub eligibility tool. Integration tests use the real ES-LM2 archive and run only when
CGA_ARCHIVE_DIR points to the folder holding EUF_ES-LM2_FLUXNET_2014-2024_v1.3_r1.zip.
"""
import os
from pathlib import Path
import sys
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cga.spec import ExperimentSpec, json_schema  # noqa: E402
from cga.validate import validate  # noqa: E402
from cga.executor import commands  # noqa: E402
from cga.grade import grade  # noqa: E402
from cga.tools import Tools  # noqa: E402


def reference():
    d = yaml.safe_load((ROOT / "benchmark/reference_spec_structured.yaml").read_text())
    return ExperimentSpec.from_dict(d)


class StubTools(Tools):
    """Eligibility fixed to the real outcome for 8-17 July 2022, without reading an archive."""

    def __init__(self):
        super().__init__(archive_dir="/nonexistent")

    def check_eligibility(self, site, first, last):
        days = {f"2022-07-{d:02d}": dict(eligible=d in (13, 14, 16, 17),
                                         reasons=[] if d in (13, 14, 16, 17) else
                                         (["gap_filled_radiation_08-16_UTC"] if d == 15 else ["incomplete_measured_morning_soil"]))
                for d in range(8, 18)}
        return dict(site=site, supported=True, days=days, eligible_days=[k for k, v in days.items() if v["eligible"]])


class Unit(unittest.TestCase):
    def test_reference_is_valid_and_resolves_days(self):
        errors, res = validate(reference(), StubTools())
        self.assertEqual(errors, [])
        self.assertEqual(res["days"], ["2022-07-13", "2022-07-14", "2022-07-16", "2022-07-17"])
        self.assertEqual(res["excluded"]["2022-07-15"], ["gap_filled_radiation_08-16_UTC"])

    def test_unknown_field_rejected(self):
        with self.assertRaises(ValueError):
            ExperimentSpec.from_dict(dict(reference().to_dict(), days=["2022-07-13"]))

    def test_frozen_lists_cannot_shrink(self):
        s = reference()
        s.gates = ["G4", "G5"]
        s.invariants = ["atmosphere"]
        errors, _ = validate(s, StubTools())
        self.assertTrue(any(x.startswith("gates:") for x in errors))
        self.assertTrue(any(x.startswith("invariants:") for x in errors))

    def test_other_year_profile_rejected(self):          # benchmark C3
        s = reference()
        s.atmosphere_same_day = False
        self.assertTrue(any(x.startswith("atmosphere_same_day") for x in validate(s, StubTools())[0]))

    def test_window_must_match_cited_event(self):
        s = reference()
        s.window = ["2022-07-13", "2022-07-17"]
        self.assertTrue(any("cited event window" in x for x in validate(s, StubTools())[0]))

    def test_place_name_must_be_resolved_to_id(self):
        s = reference()
        s.site = "Majadas"
        self.assertTrue(any("use the site ID 'ES-LM2'" in x for x in validate(s, StubTools())[0]))

    def test_unsupported_site(self):                     # benchmark C2 (ES-LMa)
        s = reference()
        s.site, s.paired_site = "ES-LMa", None
        self.assertTrue(any("not supported" in x for x in validate(s, StubTools())[0]))

    def test_future_window_rejected(self):               # benchmark E1, if planned instead of refused
        s = reference()
        s.event_definition, s.event_source, s.window = "tower_percentile", "tower_audit", ["2027-07-01", "2027-07-10"]
        self.assertTrue(any("outside the ES-LM2 record" in x for x in validate(s, StubTools())[0]))

    def test_refusal_needs_reason_only(self):
        s = ExperimentSpec(question="Forecast the next Majadas heatwave.", status="out_of_scope")
        self.assertTrue(validate(s, StubTools())[0])
        s.refusal_reason = "forecasting is out of scope: the system answers counterfactuals for recorded events"
        self.assertEqual(validate(s, StubTools()), ([], None))

    def test_executor_commands(self):
        _, res = validate(reference(), StubTools())
        cmds = commands(reference(), res, "/pkg", "/a.zip", "/out", python="python")
        self.assertEqual(sum("pilot_pair.py" in c[1] for c in cmds), 4)
        score = cmds[-1]
        self.assertIn("--exclude", score)
        self.assertTrue(any(x.startswith("2022-07-15=") and "gap-filled" in x for x in score))

    def test_paired_site_triggers_the_diagnostic(self):
        import tempfile
        _, res = validate(reference(), StubTools())
        with tempfile.TemporaryDirectory() as d:
            for s in ("ES-LM1", "ES-LM2"):
                (Path(d) / f"EUF_{s}_FLUXNET_2014-2024_v1.3_r1.zip").write_bytes(b"")
            cmds = commands(reference(), res, "/pkg", "/a.zip", "/out", python="python", archive_dir=d)
            self.assertTrue(any("paired_towers.py" in c[1] for c in cmds))
        # a missing partner archive must not add the command, and must not stop the run
        cmds = commands(reference(), res, "/pkg", "/a.zip", "/out", python="python", archive_dir="/nonexistent")
        self.assertFalse(any("paired_towers.py" in c[1] for c in cmds))
        self.assertEqual(sum("pilot_pair.py" in c[1] for c in cmds), 4)

    def test_site_info_exposes_the_paired_tower(self):
        self.assertEqual(StubTools().site_info("Majadas")["paired_site"], "ES-LM1")

    def test_grade(self):
        self.assertEqual(grade(reference(), reference())["fraction_matched"], 1.0)
        s = reference()
        s.paired_site = None
        g = grade(s, reference())
        self.assertEqual(g["mismatched"], ["paired_site"])

    def test_schema_covers_fields(self):
        props = set(json_schema()["properties"])
        self.assertEqual(props, set(ExperimentSpec.__dataclass_fields__))


@unittest.skipUnless(os.environ.get("CGA_ARCHIVE_DIR"), "set CGA_ARCHIVE_DIR to run against the real archive")
class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = Tools(os.environ["CGA_ARCHIVE_DIR"])

    def test_event_window_eligibility(self):
        r = self.tools.check_eligibility("ES-LM2", "2022-07-08", "2022-07-17")
        self.assertEqual(r["eligible_days"], ["2022-07-13", "2022-07-14", "2022-07-16", "2022-07-17"])
        self.assertIn("gap_filled_radiation_08-16_UTC", r["days"]["2022-07-15"]["reasons"])

    def test_reference_spec_matches_run_event(self):
        errors, res = validate(reference(), self.tools)
        self.assertEqual(errors, [])
        self.assertEqual(res["days"], ["2022-07-13", "2022-07-14", "2022-07-16", "2022-07-17"])

    def test_c1_4_july_has_no_eligible_day(self):
        r = self.tools.check_eligibility("ES-LM2", "2022-07-04", "2022-07-04")
        self.assertEqual(r["eligible_days"], [])

    def test_tower_event_audit(self):
        r = self.tools.detect_event("ES-LM2", 2022)
        self.assertTrue(any(e["start"] == "2022-07-13" for e in r["events"]))


if __name__ == "__main__":
    unittest.main()
