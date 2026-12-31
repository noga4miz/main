"""JSON archive of runs and the HTML report."""
import base64
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from examples import report_tool, run_tests
from main import start_emulators
from pathlib import Path
from src.testing import suite_runner
from src.testing.html_report import (
    _moving_average,
    _passed_numeric_records,
    generate_report,
    render_run_report,
)
from src.testing.result_store import list_runs, load_run, load_runs, save_run
from src.testing.test_framework import calculate_statistics
from src.utils.config import validate_config
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from support import (
    negative_test,
    _report_data,
    _figures_of, _legend_labels,
    _device_result,
    _count_mode_config,
    _run_result,
    _scenario,
    _scripted_framework,
    _sample_suite,
)


class ResultAndReportTests(unittest.TestCase):
    @negative_test
    def test_json_run_round_trip_and_duplicate_protection(self):
        config = _count_mode_config()
        run = _run_result(config)
        with tempfile.TemporaryDirectory() as directory:
            path = save_run(run, directory)
            self.assertEqual(load_run(run["run_id"], directory), run)
            self.assertEqual(list_runs(directory), [run])
            self.assertEqual(load_runs(directory, [run["run_id"]]), [run])
            self.assertEqual(load_runs(directory), [run])
            with self.assertRaises(FileExistsError):
                save_run(run, directory)
            self.assertTrue(path.is_file())

    @negative_test
    def test_json_history_rejects_filename_run_id_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            json_directory = Path(directory) / "json"
            json_directory.mkdir()
            archived_run = {"run_id": str(uuid4())}
            mismatched_path = json_directory / f"{uuid4()}.json"
            mismatched_path.write_text(json.dumps(archived_run), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not match archive filename"):
                list_runs(directory)

    def test_html_report_explains_metrics_and_shows_all_graphs(self):
        config = _count_mode_config()
        run = _run_result(config)
        report = render_run_report(run)
        data = _report_data(report)
        self.assertEqual(len(data["measurements"]), 3)
        for measurement in data["measurements"]:
            self.assertTrue(measurement["figure"].startswith("data:image/png;base64,"))
        for figure in _figures_of(run):
            labels = " ".join(_legend_labels(figure))
            self.assertIn("Moving average of last 5 passed readings", labels)
            self.assertIn("1 standard deviation (passed readings)", labels)
            trend = figure.axes[0]
            self.assertIn("Measurement cycle", trend.get_xlabel())
            self.assertEqual(trend.get_ylabel(), "Current (A)")
        keys = [m["key"] for m in data["settings"]["metrics"]]
        self.assertIn("coefficient_of_variation_percent", keys)
        self.assertTrue(data["settings"]["charts"])
        self.assertEqual(data["settings"]["trend_window"], 5)
        stats = data["measurements"][0]["stats"]
        self.assertEqual((stats["passed"], stats["failed"]), (3, 0))

        run["ammeters"]["greenlee"]["sampling"]["mode"] = "duration"
        sampling = _report_data(render_run_report(run))["measurements"][0]["sampling"]
        self.assertEqual(sampling["measured_rate_hz"], 2.0)

    def test_report_tables_and_graphs_follow_the_configuration(self):
        run = _run_result(_count_mode_config())
        analysis = run["configuration"]["analysis"]
        analysis["statistical_metrics"] = [
            "mean", "median", "standard_deviation", "minimum", "maximum",
        ]
        analysis["visualization"]["enabled"] = False
        data = _report_data(render_run_report(run))
        keys = [m["key"] for m in data["settings"]["metrics"]]
        self.assertNotIn("coefficient_of_variation_percent", keys)
        self.assertIn("median", keys)
        self.assertFalse(data["settings"]["charts"])
        self.assertTrue(all(m["figure"] is None for m in data["measurements"]))
        self.assertNotIn("data:image/png", render_run_report(run))

        analysis["visualization"]["enabled"] = True
        analysis["statistical_metrics"] = list(analysis["statistical_metrics"]) + [
            "coefficient_of_variation_percent"
        ]
        with_everything = _report_data(render_run_report(run))
        self.assertTrue(all(m["figure"] for m in with_everything["measurements"]))
        keys = [m["key"] for m in with_everything["settings"]["metrics"]]
        self.assertIn("coefficient_of_variation_percent", keys)

    @negative_test
    def test_configuration_rejects_unknown_statistics(self):
        config = _count_mode_config()
        config["analysis"]["statistical_metrics"] = list(
            config["analysis"]["statistical_metrics"]
        ) + ["kurtosis"]
        with self.assertRaisesRegex(ValueError, "unknown metric"):
            validate_config(config)

    @negative_test
    def test_report_tool_lists_runs_and_rebuilds_the_report(self):
        run = _run_result(_count_mode_config())
        with tempfile.TemporaryDirectory() as directory:
            save_run(run, directory)
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(report_tool.main(["--results-dir", directory, "list"]), 0)
                self.assertEqual(report_tool.main(["--results-dir", directory, "render"]), 0)
                self.assertEqual(
                    report_tool.main(["--results-dir", directory, "render", "--run", "zzz"]), 2
                )
            self.assertIn(run["run_id"], output.getvalue())
            self.assertTrue((Path(directory) / "html" / "latest.html").is_file())

    def test_report_shows_dates_as_plain_utc_time(self):
        run = _run_result(_count_mode_config())
        run["started_at"] = "2026-12-17T09:16:51.956123Z"
        report = render_run_report(run)
        self.assertIn("2026-12-17 09:16:51", report)
        self.assertNotIn("09:16:51.956", report)

    def test_translation_widget_is_off_by_default_and_charts_stay_untranslated(self):
        run = _run_result(_count_mode_config())
        report = render_run_report(run)
        self.assertNotIn("translate.google.com", report)
        self.assertIn('<html lang="en">', report)
        self.assertIn('class="chart-figure" translate="no"', report)

    def test_translation_widget_is_added_when_enabled(self):
        run = _run_result(_count_mode_config())
        run["configuration"]["analysis"]["translation_widget"] = True
        report = render_run_report(run)
        self.assertEqual(report.count("translate.google.com/translate_a/element.js"), 1)
        self.assertIn('id="google_translate_element"', report)

    def test_run_comparison_table_lists_each_run(self):
        config = _count_mode_config()
        first = _run_result(config)
        first["started_at"] = "2026-01-01T00:00:00Z"
        second = _run_result(config)
        second["started_at"] = "2026-01-02T00:00:00Z"
        second["ammeters"]["greenlee"]["measurements"][0]["value"] = 0.9
        data = _report_data(render_run_report(second, [first, second]))
        for measurement in data["measurements"]:
            self.assertEqual(len(measurement["history"]), 2)
        greenlee = data["measurements"][0]
        self.assertEqual(
            greenlee["history"][1]["label"], "2026-01-01 00:00:00 | " + first["run_id"][:8]
        )
        self.assertTrue(greenlee["history"][0]["latest"])
        labels = _legend_labels(_figures_of(second, [first, second])[0])
        self.assertTrue(any("Earlier run 2026-01-01 00:00:00" in n for n in labels))
        single = _report_data(render_run_report(second))
        self.assertEqual(len(single["measurements"][0]["history"]), 1)

    def test_report_attaches_failed_readings_and_ammeter_logs_to_each_test(self):
        run = _run_result(_count_mode_config())
        framework = _scripted_framework(
            _scenario(greenlee={"faults": [{"kind": "timeout", "times": 2}]}), count=10
        )
        run["ammeters"]["greenlee"] = framework.run_test("greenlee")
        log_text = (
            "2026-01-01 00:00:00,000 INFO    run started\n"
            "2026-01-01 00:00:00,001 INFO    greenlee: sampling started\n"
            "2026-01-01 00:00:00,002 WARNING entes cycle 2 failed: boom\n"
            "2026-01-01 00:00:00,003 DEBUG   greenlee cycle 1: 0.5 A passed\n"
        )
        data = _report_data(render_run_report(run, log_text=log_text))
        greenlee, entes, circutor = data["measurements"]
        failed = [r for r in greenlee["readings"] if r["status"] == "failed"]
        self.assertEqual(len(failed), 2)
        self.assertEqual(greenlee["stats"]["failed"], 2)
        self.assertEqual(greenlee["log"], ["2026-01-01 00:00:00,001 INFO    greenlee: sampling started"])
        self.assertEqual(len(entes["log"]), 1)
        self.assertIn("entes cycle 2 failed", entes["log"][0])
        self.assertEqual(circutor["log"], [])
        self.assertEqual(len(data["log"]), 3)
        self.assertFalse(any(" DEBUG " in line for line in data["log"]))
        run["ammeters"]["entes"]["measurements"] = [1.0, 1.0, 50.0, 1.0]
        run["ammeters"]["entes"]["statistics"] = calculate_statistics(
            run["ammeters"]["entes"]["measurements"]
        )
        entes = _report_data(render_run_report(run))["measurements"][1]
        self.assertGreater(
            entes["stats"]["coefficient_of_variation_percent"],
            _report_data(render_run_report(run))["settings"]["cv_warning_percent"],
        )

    def test_unit_tests_are_grouped_under_the_ammeters_they_exercise(self):
        run = _run_result(_count_mode_config())
        run["test_suite"] = suite_runner.run_suite(
            suite=_sample_suite()
        )
        run["test_suite"]["tests"][0]["devices"] = {"greenlee": "passed", "entes": "failed"}
        data = _report_data(render_run_report(run))
        self.assertTrue(data["unit_tests"]["ran"])
        self.assertEqual(len(data["unit_tests"]["tests"]), 3)
        self.assertEqual(
            data["unit_tests"]["tests"][0]["devices"], {"greenlee": "passed", "entes": "failed"}
        )
        self.assertEqual(data["unit_tests"]["tests"][1]["devices"], {})

    def test_report_is_self_contained_and_links_the_json(self):
        run = _run_result(_count_mode_config())
        with tempfile.TemporaryDirectory() as directory:
            save_run(run, directory)
            report_path = generate_report(run, directory)
            report = report_path.read_text(encoding="utf-8")
            self.assertEqual(list(report_path.parent.iterdir()), [report_path])
        self.assertNotIn("<script src=", report)
        self.assertEqual(
            _report_data(report)["run"]["json_href"], f'../json/{run["run_id"]}.json'
        )

    def test_report_lists_the_findings_in_the_supplied_code(self):
        data = _report_data(render_run_report(_run_result(_count_mode_config())))
        findings = data["findings"]
        self.assertGreaterEqual(len(findings), 7)
        for finding in findings:
            self.assertEqual(
                set(finding), {"id", "severity", "title", "where", "problem", "fix"}
            )
            self.assertIn(finding["severity"], ("high", "medium", "low"))
            self.assertTrue(finding["problem"] and finding["fix"])
        self.assertEqual(len({f["id"] for f in findings}), len(findings))

    def test_report_ranks_the_ammeters_by_reliability(self):
        run = _run_result(_count_mode_config())
        spread = {"greenlee": [1.0, 1.0, 1.1], "entes": [10.0, 50.0, 90.0], "circutor": [0.05, 0.06, 0.055]}
        for name, readings in spread.items():
            run["ammeters"][name]["measurements"] = readings
            run["ammeters"][name]["statistics"] = calculate_statistics(readings)
        ranking = _report_data(render_run_report(run))["reliability"]
        self.assertEqual({r["pass_percent"] for r in ranking}, {100.0})
        self.assertEqual(ranking, sorted(ranking, key=lambda r: r["cv"]))

        # a failed reading outweighs a low CV
        best = ranking[0]["device"]
        readings = run["ammeters"][best]["measurements"]
        readings[0] = {"cycle": 1, "value": readings[0], "status": "failed"}
        ranking = _report_data(render_run_report(run))["reliability"]
        self.assertEqual(ranking[-1]["device"], best)
        self.assertLess(ranking[-1]["pass_percent"], 100)

    def test_graph_marks_failed_readings_that_have_no_value(self):
        run = _run_result(_count_mode_config())
        reading = run["ammeters"]["greenlee"]["measurements"][0]
        reading.update(value=None, status="failed",
                       error={"type": "TimeoutError", "message": "timed out"})
        labels = _legend_labels(_figures_of(run)[0])
        self.assertIn("Failed, no value (1)", labels)

    @negative_test
    def test_html_report_rejects_invalid_run_id(self):
        with self.assertRaisesRegex(ValueError, "valid run ID"):
            render_run_report({"run_id": "../history"})

    def test_report_lists_configuration_tests_under_each_ammeter(self):
        run = _run_result(_count_mode_config())
        run["config_tests"] = [
            {
                "id": "config-fast-greenlee",
                "device": "greenlee",
                "name": "count: fast",
                "status": "passed",
                "duration": 0.2,
                "changes": "",
                "frequency_hz": 5,
                "checks": [],
                "readings": [
                    {"cycle": c, "sample_time_seconds": t, "value": 0.2, "status": "passed"}
                    for c, t in ((1, 0.0), (2, 0.2))
                ],
            }
        ]
        data = _report_data(render_run_report(run))
        test = data["config_tests"][0]
        self.assertEqual((test["kind"], test["device"]), ("config", "greenlee"))
        self.assertEqual((test["stats"]["mean"], test["stats"]["maximum"]), (0.2, 0.2))
        csv_text = base64.b64decode(test["csv"].split(",", 1)[1]).decode("utf-8")
        self.assertEqual(len(csv_text.splitlines()), 3)  # header and two readings
        self.assertIn("count: fast", csv_text)
        for figure in (test["figure"], test["timing_figure"]):
            self.assertTrue(figure.startswith("data:image/png;base64,"))
        # the sanity runs keep their graphs and the reliability ranking
        for measurement in data["measurements"]:
            self.assertTrue(measurement["figure"].startswith("data:image/png;base64,"))
        self.assertEqual(len(data["reliability"]), 3)

    def test_moving_average_uses_only_passed_values(self):
        records = [
            {"cycle": 1, "value": 10.0, "status": "passed"},
            {"cycle": 2, "value": 20.0, "status": "passed"},
            {"cycle": 3, "value": 1000.0, "status": "failed"},
            {"cycle": 4, "value": 40.0, "status": "passed"},
            {"cycle": 5, "value": 50.0, "status": "passed"},
            {"cycle": 6, "value": 60.0, "status": "passed"},
            {"cycle": 7, "value": 70.0, "status": "passed"},
        ]
        self.assertEqual(
            [record["cycle"] for record in _passed_numeric_records(records)],
            [1, 2, 4, 5, 6, 7],
        )
        average = _moving_average(records)
        self.assertEqual(average["x"], [1.0, 2.0, 4.0, 5.0, 6.0, 7.0])
        self.assertEqual(
            average["y"], [10.0, 15.0, 70 / 3, 30.0, 36.0, 48.0]
        )

    def test_report_overlays_run_measurements_with_dates(self):
        config = _count_mode_config()
        first_run = _run_result(config)
        first_run["started_at"] = "2026-01-01T00:00:00Z"
        second_run = _run_result(config)
        second_run["started_at"] = "2026-01-02T00:00:00Z"
        later_readings = {
            "greenlee": [0.3, 0.4, 0.5],
            "entes": [30.0, 40.0, 50.0],
            "circutor": [0.03, 0.04, 0.05],
        }
        for ammeter_type, readings in later_readings.items():
            result = second_run["ammeters"][ammeter_type]
            result["measurements"] = readings
            result["statistics"] = calculate_statistics(readings)

        figures = _figures_of(second_run, [first_run, second_run])
        self.assertEqual(len(figures), 3)
        for figure in figures:
            title = figure.axes[0].get_title()
            self.assertIn("2026-01-02 00:00:00", title)
            self.assertIn(second_run["run_id"][:8], title)
            self.assertTrue(
                any(
                    "2026-01-01 00:00:00" in n and first_run["run_id"][:8] in n
                    for n in _legend_labels(figure)
                )
            )

    def test_report_uses_only_the_configured_number_of_recent_runs(self):
        config = _count_mode_config()
        config["analysis"]["visualization"]["history_runs_to_compare"] = 2
        runs = []
        for day in range(1, 4):
            run = _run_result(config)
            run["started_at"] = f"2026-01-0{day}T00:00:00Z"
            runs.append(run)

        with tempfile.TemporaryDirectory() as directory:
            for run in runs:
                save_run(run, directory)
            report_path = generate_report(runs[-1], directory)
            report = report_path.read_text(encoding="utf-8")
        data = _report_data(report)
        self.assertEqual(data["run"]["runs_in_graphs"], 2)
        for measurement in data["measurements"]:
            labels = " ".join(h["label"] for h in measurement["history"])
            self.assertNotIn("2026-01-01", labels)
            self.assertIn("2026-01-02 00:00:00", labels)
            self.assertIn("2026-01-03 00:00:00", labels)

    def test_runner_archives_json_and_generates_html(self):
        config = _count_mode_config()
        with tempfile.TemporaryDirectory() as directory:
            config["result_management"]["output_directory"] = directory
            framework = SimpleNamespace(
                config=config,
                scenario=None,
                run_test=lambda name: _device_result(config, name),
            )
            with patch.object(
                run_tests, "AmmeterTestFramework", return_value=framework
            ):
                with patch.object(
                    run_tests, "start_emulator_fleet", return_value={}
                ) as start_emulators:
                    with redirect_stdout(io.StringIO()):
                        results = [run_tests.main(), run_tests.main()]

            self.assertEqual(start_emulators.call_count, 2)
            self.assertEqual(
                [result["status"] for result in results],
                ["passed", "passed"],
            )
            run_ids = [result["run_id"] for result in results]
            self.assertNotEqual(run_ids[0], run_ids[1])
            self.assertEqual(len(list_runs(directory)), 2)
            for run_id in run_ids:
                json_path = Path(directory) / "json" / f"{run_id}.json"
                self.assertTrue(json_path.is_file())
            report_path = Path(directory) / "html" / "latest.html"
            self.assertTrue(report_path.is_file())
            self.assertIn(run_ids[-1], report_path.read_text(encoding="utf-8"))
            self.assertEqual(
                list((Path(directory) / "html").glob("*.html")),
                [report_path],
            )


if __name__ == "__main__":
    unittest.main()
