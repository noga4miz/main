"""Runs the project's unittest suite and returns JSON-serializable results.

The results are stored with each measurement run so the HTML report can show
the automated checks next to the measurements, grouped by requirement.
"""
import io
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ..utils.config import PROJECT_ROOT


TESTS_DIRECTORY = PROJECT_ROOT / "tests"

# Requirement labels: R-numbers are the explicit requirements tracked in
# ammeter-automation-plan.en.md; EH, BX and BV are evaluation criteria and
# bonus items.
REQUIREMENT_TITLES = {
    "R1": "main.py works and returns data",
    "R3": "Unified API for all three ammeters",
    "R4": "Configurable count, duration, frequency and timing",
    "R5": "Statistics: mean, median, standard deviation, min, max",
    "R6": "Unique run ID and metadata, saved and reloaded",
    "R8": "Retrieval and comparison of historical runs",
    "R9": "Fixes to the supplied emulator code",
    "R10": "Minimal dependencies",
    "R15": "Clear, informative result reporting",
    "EH": "Error handling",
    "LG": "Logging of runs and failures",
    "BX": "Bonus: error simulation (scenario runs)",
    "BV": "Bonus: visualization",
}

TEST_REQUIREMENTS = {
    "test_default_configuration_contains_all_devices": "R3",
    "test_count_mode_rejects_duration_settings": "R4",
    "test_measurement_count_must_be_an_integer": "R4",
    "test_history_comparison_limit_is_capped_at_five": "R8",
    "test_invalid_port_is_rejected": "EH",
    "test_emulator_command_must_match_device": "R9",
    "test_client_parses_numeric_responses_and_rejects_errors": "R9",
    "test_statistics_use_sample_standard_deviation": "R5",
    "test_run_reports_all_known_value_statistics": "R5",
    "test_count_run_collects_configured_samples": "R4",
    "test_measurement_request_works_for_every_ammeter": "R3",
    "test_out_of_range_measurement_fails_explicitly": "EH",
    "test_failed_sample_does_not_stop_remaining_count_samples": "EH",
    "test_connection_errors_are_recorded_for_all_devices": "EH",
    "test_duration_mode_collects_readings": "R4",
    "test_duration_sampling_uses_configured_schedule_and_duration": "R4",
    "test_count_mode_with_frequency_paces_the_configured_count": "R4",
    "test_count_mode_rejects_non_positive_frequency": "R4",
    "test_main_returns_a_reading_for_every_ammeter": "R1",
    "test_framework_samples_every_live_ammeter": "R3",
    "test_live_ammeter_rejects_wrong_command_explicitly": "EH",
    "test_live_ammeter_unreachable_port_is_recorded": "EH",
    "test_json_run_round_trip_and_duplicate_protection": "R6",
    "test_json_history_rejects_filename_run_id_mismatch": "R8",
    "test_html_report_explains_metrics_and_shows_all_graphs": "R15",
    "test_report_attaches_failed_readings_and_ammeter_logs_to_each_test": "R15",
    "test_report_is_self_contained_and_links_the_json": "R15",
    "test_report_lists_the_findings_in_the_supplied_code": "R9",
    "test_report_ranks_the_ammeters_by_reliability": "BV",
    "test_graph_marks_failed_readings_that_have_no_value": "R15",
    "test_unit_tests_are_grouped_under_the_ammeters_they_exercise": "R15",
    "test_looping_tests_report_one_result_per_ammeter": "R15",
    "test_report_tables_and_graphs_follow_the_configuration": "R15",
    "test_configuration_rejects_unknown_statistics": "R15",
    "test_run_comparison_table_lists_each_run": "R8",
    "test_html_report_rejects_invalid_run_id": "EH",
    "test_moving_average_uses_only_passed_values": "BV",
    "test_report_overlays_run_measurements_with_dates": "R8",
    "test_report_uses_only_the_configured_number_of_recent_runs": "R8",
    "test_runner_archives_json_and_generates_html": "R6",
    "test_report_shows_the_run_log_without_debug_lines": "LG",
    "test_report_without_a_readable_log_has_no_log_section": "LG",
    "test_report_shows_dates_as_plain_utc_time": "R15",
    "test_report_command_lists_runs_and_rebuilds_the_report": "R8",
    "test_translation_widget_is_off_by_default_and_charts_stay_untranslated": "R15",
    "test_translation_widget_is_added_when_enabled": "R15",
    "test_translation_widget_must_be_a_boolean": "R15",
    "test_logger_writes_levels_to_a_file_per_run": "LG",
    "test_framework_logs_failed_readings_with_their_reason": "LG",
    "test_runner_writes_a_log_and_records_its_name": "LG",
    "test_unresponsive_device_stops_the_run_early": "EH",
    "test_a_success_resets_the_failure_streak_and_limit_can_be_off": "EH",
    "test_suite_results_are_serializable_and_grouped": "R15",
    "test_report_lists_configuration_tests_under_each_ammeter": "R15",
    "test_csv_has_one_row_per_reading": "R6",
    "test_report_shows_automated_test_results": "R15",
    "test_every_test_is_mapped_to_a_requirement": "R15",
    "test_a_port_nobody_listens_on_is_a_refused_connection": "EH",
    "test_consecutive_faults_stop_the_run_like_a_dead_device": "EH",
    "test_each_server_misbehaviour_surfaces_as_its_own_error": "EH",
    "test_every_fault_kind_fails_the_way_the_real_client_reports_it": "BX",
    "test_expectations_are_compared_with_the_result": "BX",
    "test_invalid_scenarios_are_rejected_with_a_reason": "EH",
    "test_plan_places_explicit_and_random_faults": "BX",
    "test_scenario_file_loads_and_drives_a_full_run_without_emulators": "BX",
    "test_scenario_report_is_marked_and_shows_the_expected_column": "R15",
    "test_scenario_runs_stay_out_of_the_comparison_with_real_runs": "BX",
    "test_the_device_keeps_answering_after_each_fault": "EH",
    "test_unfaulted_readings_are_repeatable_and_inside_the_range": "BX",
}


ALL_AMMETERS = ("greenlee", "entes", "circutor")

# Tests that exercise devices without a `subTest(ammeter=...)` loop. A test that
# only uses one device as a convenient example is not listed: the report shows
# it under "General". Tests that loop with `subTest(ammeter=name)` are detected
# automatically, with one result per device.
TEST_DEVICES = {
    "test_default_configuration_contains_all_devices": ALL_AMMETERS,
    "test_main_returns_a_reading_for_every_ammeter": ALL_AMMETERS,
    "test_live_ammeter_rejects_wrong_command_explicitly": ("greenlee",),
    "test_live_ammeter_unreachable_port_is_recorded": ("greenlee",),
}


def _iter_tests(suite: unittest.TestSuite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _iter_tests(item)
        else:
            yield item


def discover_tests(
    tests_directory: Union[str, Path] = TESTS_DIRECTORY,
) -> unittest.TestSuite:
    return unittest.defaultTestLoader.discover(
        str(tests_directory), top_level_dir=str(tests_directory)
    )


def count_tests(tests_directory: Union[str, Path] = TESTS_DIRECTORY) -> int:
    """Number of unit tests that exist, without running them."""
    return sum(1 for _ in _iter_tests(discover_tests(tests_directory)))


def method_name_of(test_id: str) -> str:
    return test_id.rsplit(".", 1)[-1]


def _description(method_name: str) -> str:
    return method_name[5:].replace("_", " ") if method_name.startswith("test_") else method_name


class _Collector(unittest.TestResult):
    def __init__(self) -> None:
        super().__init__()
        self.records: List[Dict[str, Any]] = []
        self._started: float = 0.0
        self._problem: Optional[str] = None
        self._skip: Optional[str] = None
        self._devices: Dict[str, str] = {}

    def startTest(self, test) -> None:
        super().startTest(test)
        self._started = time.monotonic()
        self._problem = None
        self._skip = None
        self._devices = {}

    def addFailure(self, test, err) -> None:
        super().addFailure(test, err)
        self._problem = self._problem or self.failures[-1][1]

    def addError(self, test, err) -> None:
        super().addError(test, err)
        self._problem = self._problem or self.errors[-1][1]

    def addSubTest(self, test, subtest, err) -> None:
        super().addSubTest(test, subtest, err)
        params = getattr(subtest, "params", None)
        if params is not None and "ammeter" in params:
            name = str(params["ammeter"])
            state = "failed" if err is not None else "passed"
            if self._devices.get(name) != "failed":
                self._devices[name] = state
        if err is not None and self._problem is None:
            problems = self.failures + self.errors
            self._problem = problems[-1][1] if problems else "subtest failed"

    def addSkip(self, test, reason) -> None:
        super().addSkip(test, reason)
        self._skip = reason

    def stopTest(self, test) -> None:
        super().stopTest(test)
        method = method_name_of(test.id())
        status = "failed" if self._problem else ("skipped" if self._skip else "passed")
        devices = dict(self._devices) or {
            name: status for name in TEST_DEVICES.get(method, ())
        }
        self.records.append(
            {
                "id": test.id(),
                "group": test.id().split(".")[-2] if "." in test.id() else "",
                "name": method,
                "description": _description(method),
                "requirement": TEST_REQUIREMENTS.get(method),
                "devices": devices,
                # Set by the @negative_test decorator in tests/support.py.
                "negative": getattr(getattr(test, method, None), "negative", False),
                "status": status,
                "duration_seconds": time.monotonic() - self._started,
                "message": self._problem or self._skip,
            }
        )


def run_suite(
    tests_directory: Union[str, Path] = TESTS_DIRECTORY,
    suite: Optional[unittest.TestSuite] = None,
) -> Dict[str, Any]:
    collector = _Collector()
    started = time.monotonic()
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        (suite or discover_tests(tests_directory)).run(collector)
    tests = collector.records
    counts = {
        status: sum(test["status"] == status for test in tests)
        for status in ("passed", "failed", "skipped")
    }
    by_requirement: Dict[str, Dict[str, Any]] = {}
    for test in tests:
        key = test["requirement"] or "other"
        entry = by_requirement.setdefault(
            key,
            {
                "title": REQUIREMENT_TITLES.get(key, "Other checks"),
                "total": 0,
                "passed": 0,
                "failed": 0,
            },
        )
        entry["total"] += 1
        if test["status"] == "passed":
            entry["passed"] += 1
        elif test["status"] == "failed":
            entry["failed"] += 1
    return {
        "status": "passed" if counts["failed"] == 0 and tests else "failed",
        "total": len(tests),
        **counts,
        "duration_seconds": time.monotonic() - started,
        "by_requirement": by_requirement,
        "tests": tests,
    }
