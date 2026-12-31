"""Scenario runs: scripted faults and expectations, no emulators."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from examples import run_tests
from pathlib import Path
from src.testing.html_report import generate_report, render_run_report
from src.testing.result_store import load_run, save_run
from src.testing.scenario import (
    build_fault_plan,
    check_expectations,
    load_scenario,
    validate_scenario,
)
from src.testing.test_framework import AmmeterTestFramework
from unittest.mock import patch
from support import (
    negative_test,
    _report_data,
    _count_mode_config,
    _write_config,
    _run_result,
    _scenario,
    _scripted_framework,
)


class ScenarioTests(unittest.TestCase):
    """Scripted runs: results come from a JSON file, no emulator is started."""

    NAMES = ("greenlee", "entes", "circutor")

    def test_plan_places_explicit_and_random_faults(self):
        faults = [
            {"kind": "timeout", "at_cycle": 2},
            {"kind": "connection_error", "from_cycle": 4, "to_cycle": 6},
            {"kind": "empty_response", "cycles": [9, 10]},
            {"kind": "invalid_response", "times": 3},
        ]
        plan = build_fault_plan(faults, 20, seed=1, ammeter_type="entes")
        self.assertEqual(plan[2], "timeout")
        self.assertEqual({plan[c] for c in (4, 5, 6)}, {"connection_error"})
        self.assertEqual({plan[c] for c in (9, 10)}, {"empty_response"})
        self.assertEqual(list(plan.values()).count("invalid_response"), 3)
        self.assertEqual(plan, build_fault_plan(faults, 20, seed=1, ammeter_type="entes"))
        self.assertNotEqual(plan, build_fault_plan(faults, 20, seed=2, ammeter_type="entes"))
        self.assertNotEqual(plan, build_fault_plan(faults, 20, seed=1, ammeter_type="greenlee"))

    @negative_test
    def test_invalid_scenarios_are_rejected_with_a_reason(self):
        good = {"kind": "timeout", "at_cycle": 1}
        cases = {
            "not an object": [],
            "unknown ammeter": _scenario(toaster={"faults": []}),
            "unknown fault kind": _scenario(greenlee={"faults": [{"kind": "smoke", "at_cycle": 1}]}),
            "two placements": _scenario(greenlee={"faults": [{"kind": "timeout", "at_cycle": 1, "times": 2}]}),
            "no placement": _scenario(greenlee={"faults": [{"kind": "timeout"}]}),
            "bad cycle": _scenario(greenlee={"faults": [{"kind": "timeout", "at_cycle": 0}]}),
            "reversed range": _scenario(greenlee={"faults": [{"kind": "timeout", "from_cycle": 5, "to_cycle": 2}]}),
            "unknown expectation": _scenario(greenlee={"faults": [good], "expect": {"mood": "good"}}),
            "bad expected status": _scenario(greenlee={"faults": [good], "expect": {"status": "meh"}}),
        }
        for label, scenario in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    validate_scenario(scenario, self.NAMES)
        validate_scenario(_scenario(greenlee={"faults": [good]}), self.NAMES)
        for faults in ([{"kind": "timeout", "at_cycle": 99}],
                       [{"kind": "timeout", "at_cycle": 1}, {"kind": "empty_response", "at_cycle": 1}],
                       [{"kind": "timeout", "times": 30}]):
            with self.subTest(faults=faults):
                with self.assertRaises(ValueError):
                    build_fault_plan(faults, 20, seed=0, ammeter_type="greenlee")

    @negative_test
    def test_every_fault_kind_fails_the_way_the_real_client_reports_it(self):
        faults = [
            {"kind": "connection_error", "at_cycle": 1},
            {"kind": "timeout", "at_cycle": 2},
            {"kind": "empty_response", "at_cycle": 3},
            {"kind": "invalid_response", "at_cycle": 4},
            {"kind": "out_of_range", "at_cycle": 5},
        ]
        framework = _scripted_framework(_scenario(greenlee={"faults": faults}), count=10)
        result = framework.run_test("greenlee")
        errors = {m["cycle"]: m["error"] for m in result["measurements"] if m["error"]}
        self.assertEqual(
            {c: e["type"] for c, e in errors.items()},
            {1: "ConnectionRefusedError", 2: "TimeoutError", 3: "ConnectionError",
             4: "ValueError", 5: "ValueError"},
        )
        self.assertIn("Connection refused", errors[1]["message"])
        self.assertIn("returned no data", errors[3]["message"])
        self.assertIn("outside the configured range", errors[5]["message"])
        self.assertEqual(
            [m["scenario_fault"] for m in result["measurements"][:5]],
            ["connection_error", "timeout", "empty_response", "invalid_response", "out_of_range"],
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["statistics"]["failed"]["count"], 5)

    def test_unfaulted_readings_are_repeatable_and_inside_the_range(self):
        values = []
        for _ in range(2):
            framework = _scripted_framework(_scenario(entes={"faults": []}), count=8)
            result = framework.run_test("entes")
            values.append([m["value"] for m in result["measurements"]])
            self.assertEqual(result["status"], "passed")
        self.assertEqual(values[0], values[1])
        lower, upper = framework.config["ammeters"]["entes"]["current_range_a"]
        self.assertTrue(all(lower <= v <= upper for v in values[0]))

    @negative_test
    def test_expectations_are_compared_with_the_result(self):
        faults = [{"kind": "timeout", "times": 2}]
        framework = _scripted_framework(
            _scenario(greenlee={"faults": faults, "expect": {"status": "failed", "failed": 2, "passed": 18}}),
            count=20,
        )
        result = framework.run_test("greenlee")
        self.assertTrue(result["expectation"]["ok"])
        wrong = check_expectations(result, {"failed": 3, "stopped_early": False, "attempts": 20})
        self.assertFalse(wrong["ok"])
        self.assertEqual({c["name"]: c["ok"] for c in wrong["checks"]},
                         {"attempts": True, "failed": False, "stopped_early": True})

    @negative_test
    def test_consecutive_faults_stop_the_run_like_a_dead_device(self):
        faults = [{"kind": "connection_error", "from_cycle": 3, "to_cycle": 12}]
        framework = _scripted_framework(
            _scenario(entes={"faults": faults, "expect": {"stopped_early": True, "attempts": 7}}),
            count=20,
        )
        result = framework.run_test("entes")
        self.assertEqual(result["error"]["type"], "DeviceUnresponsive")
        self.assertTrue(result["expectation"]["ok"])

    @negative_test
    def test_scenario_file_loads_and_drives_a_full_run_without_emulators(self):
        config = _count_mode_config()
        scenario = _scenario(
            greenlee={"faults": [{"kind": "timeout", "times": 2}],
                      "expect": {"status": "failed", "failed": 2}},
            entes={"faults": [], "expect": {"status": "passed"}},
            circutor={"faults": [], "expect": {"status": "passed"}},
        )
        with tempfile.TemporaryDirectory() as directory:
            config["result_management"]["output_directory"] = directory
            scenario_path = Path(directory) / "scenario.json"
            scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
            self.assertEqual(load_scenario(scenario_path, self.NAMES), scenario)
            with patch.object(run_tests, "start_emulator_fleet") as fleet, redirect_stdout(io.StringIO()):
                with patch.object(
                    run_tests, "AmmeterTestFramework",
                    side_effect=lambda path: AmmeterTestFramework(_write_config(directory, config)),
                ):
                    result = run_tests.main(scenario_path=scenario_path)
            fleet.assert_not_called()
            self.assertEqual(result["status"], "passed")
            self.assertTrue(result["scenario"]["expectations_met"])
            self.assertIsNone(result["test_suite"])
            saved = load_run(result["run_id"], directory)
            self.assertEqual(saved["scenario"]["name"], "test")
            self.assertTrue((Path(directory) / "html" / "latest_scenario.html").is_file())
            self.assertFalse((Path(directory) / "html" / "latest.html").exists())

            scenario["ammeters"]["entes"]["expect"] = {"status": "failed"}
            scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
            with redirect_stdout(io.StringIO()), patch.object(
                run_tests, "AmmeterTestFramework",
                side_effect=lambda path: AmmeterTestFramework(_write_config(directory, config)),
            ):
                unmet = run_tests.main(scenario_path=scenario_path)
            self.assertEqual(unmet["status"], "failed")

    def test_scenario_report_is_marked_and_shows_the_expected_column(self):
        framework = _scripted_framework(
            _scenario(greenlee={"faults": [{"kind": "timeout", "times": 2}],
                                "expect": {"status": "failed", "failed": 5}}),
            count=10,
        )
        run = _run_result(framework.config)
        run["ammeters"]["greenlee"] = framework.run_test("greenlee")
        run["scenario"] = {"name": "test", "seed": 3, "expectations_met": False}
        report = render_run_report(run)
        data = _report_data(report)
        self.assertIn('<div class="scenario-badge" translate="no">Scenario run</div>', report)
        self.assertIn('class="scenario"', report)
        self.assertEqual(data["run"]["scenario"]["name"], "test")
        greenlee = data["measurements"][0]
        failed_check = [c for c in greenlee["expectation"] if not c["ok"]][0]
        self.assertEqual(
            (failed_check["name"], failed_check["expected"], failed_check["actual"]),
            ("failed", "5", "2"),
        )
        self.assertFalse(data["unit_tests"]["ran"])
        real = _report_data(render_run_report(_run_result(framework.config)))
        self.assertIsNone(real["run"]["scenario"])
        self.assertEqual(real["measurements"][0]["expectation"], [])

    def test_scenario_runs_stay_out_of_the_comparison_with_real_runs(self):
        config = _count_mode_config()
        config["analysis"]["visualization"]["history_runs_to_compare"] = 3
        real, scripted = _run_result(config), _run_result(config)
        real["started_at"], scripted["started_at"] = "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        scripted["scenario"] = {"name": "x", "seed": 0, "expectations_met": True}
        latest = _run_result(config)
        latest["started_at"] = "2026-01-03T00:00:00Z"
        with tempfile.TemporaryDirectory() as directory:
            for run in (real, scripted):
                save_run(run, directory)
            report = generate_report(latest, directory).read_text(encoding="utf-8")
        self.assertIn(real["run_id"][:8], report)
        self.assertNotIn(scripted["run_id"][:8], report)


if __name__ == "__main__":
    unittest.main()
