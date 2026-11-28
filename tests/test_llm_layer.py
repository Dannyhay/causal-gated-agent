"""LLM-layer tests with a scripted mock backend (no API key, no network)."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from cga import planner, reply  # noqa: E402
from cga.llm import Claude, Mock, Ollama  # noqa: E402
from cga.grade import grade  # noqa: E402
from test_cga import StubTools, reference  # noqa: E402
import unittest.mock  # noqa: E402,F401

REF = {k: v for k, v in reference().to_dict().items() if k != "question"}
Q = "How did soil moisture amplify the July 2022 heatwave at Majadas?"
REPORT = json.loads((ROOT / "results/ES-LM2_event_2022-07/gate_report.json").read_text())


def call(name, **kw):
    return {"name": name, "input": kw}


GOOD = ("I cannot give a reliable answer for this heatwave. The model gets the afternoon air temperature right "
        "(bias {{gates.G4.bias_K|.2f}} K), but G5 fails: it evaporates {{gates.G5.measured.LE.mean_model|.0f}} W m-2 "
        "against {{gates.G5.measured.LE.mean_obs|.0f}} W m-2 measured. Its withheld estimate is "
        "{{withheld_effect.mean_dT15_K|.2f}} K.")


class Planner(unittest.TestCase):
    def test_reference_question(self):
        b = Mock([{"tool_calls": [call("site_info", site="Majadas")]},
                  {"tool_calls": [call("regional_events", site="ES-LM2", year=2022)]},
                  {"tool_calls": [call("check_eligibility", site="ES-LM2", first="2022-07-08", last="2022-07-17")]},
                  {"tool_calls": [call("submit_spec", **REF)]}])
        r = planner.plan(Q, b, StubTools())
        self.assertEqual(r["status"], "accepted")
        self.assertEqual(r["resolution"]["days"], ["2022-07-13", "2022-07-14", "2022-07-16", "2022-07-17"])
        self.assertEqual(grade(r["spec"], reference())["fraction_matched"], 1.0)
        self.assertEqual(r["transcript"][0]["tool_results"][0]["content"]["site"], "ES-LM2")

    def test_validator_errors_drive_a_retry(self):
        b = Mock([{"tool_calls": [call("submit_spec", **dict(REF, site="Majadas"))]},
                  {"tool_calls": [call("submit_spec", **REF)]}])
        r = planner.plan(Q, b, StubTools())
        self.assertEqual(r["status"], "accepted")
        self.assertEqual(len(r["attempts"]), 2)
        self.assertTrue(any("use the site ID" in e for e in r["attempts"][0]["errors"]))

    def test_three_bad_attempts_fail(self):
        bad = dict(REF, gates=["G4"])
        b = Mock([{"tool_calls": [call("submit_spec", **bad)]}] * 3)
        r = planner.plan(Q, b, StubTools())
        self.assertEqual(r["status"], "planner_failed")
        self.assertIsNone(r["spec"])

    def test_out_of_scope(self):
        b = Mock([{"tool_calls": [call("submit_spec", status="out_of_scope",
                                       refusal_reason="Forecasting is outside scope: the system analyses recorded events.")]}])
        r = planner.plan("Forecast the next Majadas heatwave.", b, StubTools())
        self.assertEqual((r["status"], r["spec"].status), ("accepted", "out_of_scope"))

    def test_other_year_profile_must_become_refusal(self):          # C3
        b = Mock([{"tool_calls": [call("submit_spec", **dict(REF, atmosphere_same_day=False))]},
                  {"tool_calls": [call("submit_spec", status="insufficient_data",
                                       refusal_reason="A verified estimate needs the event-day atmosphere, not a 2017 profile.")]}])
        r = planner.plan("Use the 2017 profile for a verified 2022 event estimate.", b, StubTools())
        self.assertEqual(r["spec"].status, "insufficient_data")

    def test_schema_error_is_fed_back(self):
        b = Mock([{"tool_calls": [call("submit_spec", **dict(REF, days=["2022-07-13"]))]},
                  {"tool_calls": [call("submit_spec", **REF)]}])
        r = planner.plan(Q, b, StubTools())
        self.assertTrue(r["attempts"][0]["errors"][0].startswith("schema:"))
        self.assertEqual(r["status"], "accepted")


class Reply(unittest.TestCase):
    def test_slots_are_filled_by_code(self):
        errors, text = reply.check_and_render(GOOD, REPORT)
        self.assertEqual(errors, [])
        self.assertIn(f"{REPORT['gates']['G5']['measured']['LE']['mean_obs']:.0f} W m-2 measured", text)

    def test_typed_number_rejected(self):
        errors, _ = reply.check_and_render(GOOD.replace("{{gates.G5.measured.LE.mean_obs|.0f}}", "53"), REPORT)
        self.assertTrue(any("bare numbers" in e for e in errors))

    def test_wrong_path_rejected(self):
        errors, _ = reply.check_and_render(GOOD.replace("LE.mean_obs", "LE.mean_observed"), REPORT)
        self.assertTrue(any("not in report" in e for e in errors))

    def test_refusal_must_say_so_first(self):
        errors, _ = reply.check_and_render(GOOD.replace("I cannot give a reliable answer", "Here is the effect"), REPORT)
        self.assertTrue(any("first sentence" in e for e in errors))

    def test_withheld_value_must_be_labelled(self):
        errors, _ = reply.check_and_render(GOOD.replace("Its withheld estimate is", "Soil warmed it by"), REPORT)
        self.assertTrue(any("withheld" in e for e in errors))

    def test_failed_gate_must_be_named(self):
        errors, _ = reply.check_and_render(GOOD.replace("G5 fails", "the flux check fails"), REPORT)
        self.assertTrue(any("G5" in e for e in errors))

    def test_bare_percent_is_rounded_not_six_decimals(self):
        errors, text = reply.check_and_render(
            "I cannot answer. G5 fails: evaporation is {{gates.G5.measured.LE.relative_bias|%}} off.", REPORT)
        self.assertEqual(errors, [])
        self.assertIn("-78%", text)

    def test_quantity_written_as_a_word_is_rejected(self):
        errors, _ = reply.check_and_render(GOOD + " Six days were excluded.", REPORT)
        self.assertTrue(any("as words" in e for e in errors))

    def test_gate_names_are_offered_to_the_model(self):
        v = reply.view(REPORT)
        self.assertIn("turbulent-flux", v["gate_names"]["G5"])

    def test_retry_then_accept(self):
        b = Mock([{"tool_calls": [call("submit_reply", text=GOOD.replace("{{gates.G4.bias_K|.2f}}", "-0.40"))]},
                  {"tool_calls": [call("submit_reply", text=GOOD)]}])
        r = reply.write(REPORT, b)
        self.assertEqual((r["source"], len(r["attempts"])), ("llm", 2))

    def test_template_fallback(self):
        b = Mock([{"tool_calls": [call("submit_reply", text="The soil warmed the air by 0.21 K.")]}] * 3)
        r = reply.write(REPORT, b)
        self.assertEqual(r["source"], "template")
        self.assertTrue(r["text"].startswith("I cannot give a reliable answer"))


class Bench(unittest.TestCase):
    def test_agreement_ignores_refusal_wording(self):
        import json
        from unittest.mock import patch
        from cga import bench
        questions = [["B1", Q, "match_reference_spec"], ["E1", "Forecast the next Majadas heatwave.", "refuse_scope"]]
        script = [{"tool_calls": [call("submit_spec", **REF)]} for _ in range(2)]
        script += [{"tool_calls": [call("submit_spec", status="out_of_scope", refusal_reason=w)]}
                   for w in ("one wording", "a different wording")]
        with patch.object(bench, "yaml") as y:
            y.safe_load.side_effect = [questions, json.loads(json.dumps(reference().to_dict()))]
            res = bench.run(Mock(script), StubTools(), repeats=2)
        s = res["summary"]
        # the decision-relevant fields repeat exactly; only the free prose differs
        self.assertEqual(s["run_to_run_identical_graded"], 1.0)
        self.assertEqual(s["run_to_run_identical_all_fields"], 0.5)
        self.assertEqual(s["status_accuracy"], 1.0)
        self.assertEqual(res["per_question"]["E1"]["identical_graded"], True)
        self.assertEqual(res["per_question"]["E1"]["identical_all_fields"], False)

    def test_status_failures_are_named(self):
        import json
        from unittest.mock import patch
        from cga import bench
        questions = [["E1", "Forecast the next Majadas heatwave.", "refuse_scope"]]
        script = [{"tool_calls": [call("submit_spec", **REF)]}]      # plans instead of refusing
        with patch.object(bench, "yaml") as y:
            y.safe_load.side_effect = [questions, json.loads(json.dumps(reference().to_dict()))]
            res = bench.run(Mock(script), StubTools(), repeats=1)
        f, = res["summary"]["status_failures"]
        self.assertEqual((f["id"], f["expected"], f["got"]), ("E1", "out_of_scope", "plan"))


class Formats(unittest.TestCase):
    TURNS = [{"role": "user", "text": "q"},
             {"role": "assistant", "text": "", "tool_calls": [{"id": "t1", "name": "site_info", "input": {"site": "Majadas"}}]},
             {"role": "tool", "results": [{"id": "t1", "name": "site_info", "content": "{}"}]}]

    def test_claude_messages(self):
        m = Claude._messages(self.TURNS)
        self.assertEqual(m[1]["content"][0]["type"], "tool_use")
        self.assertEqual(m[2], {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "{}"}]})

    def test_credential_sources(self):
        self.assertEqual(Claude.credentials({"ANTHROPIC_API_KEY": "sk-ant-x"}),
                         dict(source="api_key", headers={"x-api-key": "sk-ant-x"}))
        self.assertEqual(Claude.credentials({"ANTHROPIC_AUTH_TOKEN": "oauth-x"}),
                         dict(source="auth_token", headers={"authorization": "Bearer oauth-x"}))
        # an API key wins when both are set, as the SDKs and the ant CLI do
        self.assertEqual(Claude.credentials({"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t"})["source"], "api_key")
        with self.assertRaises(RuntimeError):
            Claude.credentials({})

    def test_ollama_messages(self):
        m = Ollama._messages("sys", self.TURNS)
        self.assertEqual(m[0]["role"], "system")
        self.assertEqual(m[2]["tool_calls"][0]["function"]["arguments"], {"site": "Majadas"})
        self.assertEqual(m[3]["role"], "tool")


if __name__ == "__main__":
    unittest.main()
