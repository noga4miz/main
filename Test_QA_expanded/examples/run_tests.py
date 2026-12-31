"""Run the test campaign: real emulators, or a scripted scenario.

  python -m examples.run_tests                          # real run, with unit tests
  python -m examples.run_tests --no-suite               # real run, without them
  python -m examples.run_tests --scenario scenario.json # scripted results, no emulators
"""
import argparse
from pathlib import Path
from typing import Any, Dict, Optional, Union
from uuid import uuid4

from config_tests.support import run_matrix
from main import start_emulator_fleet
from src.testing.analysis_export import save_csv
from src.testing.html_report import generate_report
from src.testing.result_store import save_run
from src.testing.scenario import ScenarioPlayer, load_scenario
from src.testing.suite_runner import count_tests, run_suite
from src.testing.test_framework import AmmeterTestFramework, run_all
from src.utils.Utils import utc_now
from src.utils.logger import TestLogger

STATISTIC_NAMES = ("mean", "median", "standard_deviation", "minimum", "maximum")


def main(
    config_path: Optional[Union[str, Path]] = None,
    include_test_suite: bool = False,
    scenario_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    framework = AmmeterTestFramework(config_path)
    if scenario_path is not None:
        framework.scenario = ScenarioPlayer(
            load_scenario(scenario_path, framework.config["ammeters"])
        )
        include_test_suite = False  # the unit tests check the code, not scripted data
    run_id = str(uuid4())
    logger = TestLogger(
        run_id, framework.config["result_management"]["output_directory"]
    )
    framework.logger = logger
    try:
        return _run(framework, config_path, include_test_suite, run_id, logger)
    finally:
        logger.close()


def _run_unit_tests(logger: TestLogger) -> Dict[str, Any]:
    suite = run_suite()
    summary = (
        f"{suite['passed']} passed, {suite['failed']} failed, "
        f"{suite['skipped']} skipped"
    )
    print(f"Automated tests: {summary} (of {suite['total']})")
    logger.info(f"Unit tests: {summary}")
    for test in suite["tests"]:
        if test["status"] == "failed":
            print(f"  FAILED {test['id']}")
            logger.error(f"Unit test failed: {test['id']}")
    return suite


def _print_result(ammeter_type: str, result: Dict[str, Any]) -> None:
    sampling = result["sampling"]
    print(
        f"{ammeter_type.title()}: {result['status'].upper()} "
        f"({sampling['attempted_count']} attempts, "
        f"{sampling['collected_count']} numeric readings)"
    )
    for outcome in ("passed", "failed"):
        statistics = result["statistics"][outcome]
        print(f"  {outcome.title()}: {statistics['count']} ({statistics['numeric_count']} numeric)")
        if statistics["numeric_count"]:
            for name in STATISTIC_NAMES:
                value = statistics[name]
                formatted = "N/A" if value is None else f"{value:.6f} A"
                print(f"    {name.replace('_', ' ').title()}: {formatted}")
    failures = [m for m in result["measurements"] if m["error"] is not None]
    for measurement in failures[:3]:
        print(f"  Cycle {measurement['cycle']} failed: {measurement['error']['message']}")
    if len(failures) > 3:
        print(f"  ... and {len(failures) - 3} more failures")
    if result["error"] is not None:
        print(f"  Error: {result['error']['message']}")
    expectation = result.get("expectation")
    if expectation and expectation["checks"]:
        for check in expectation["checks"]:
            mark = "ok" if check["ok"] else "MISMATCH"
            print(
                f"  Expected {check['name']} = {check['expected']}, "
                f"got {check['actual']}: {mark}"
            )


def _sample_all(framework: Any, logger: TestLogger):
    """Run every ammeter; return (results, startup_error)."""
    if framework.scenario is None: # if we use with mock emulators, we don't start real ones
        try:
            start_emulator_fleet(framework.config)
        except (OSError, ValueError) as exc:
            logger.error(f"Emulator startup failed: {exc}")
            return {}, {"type": type(exc).__name__, "message": str(exc)}
    results = run_all(framework, framework.config["ammeters"])
    for ammeter_type, result in results.items():
        _print_result(ammeter_type, result)
    return results, None


def _run(
    framework: Any,
    config_path: Optional[Union[str, Path]],
    include_test_suite: bool,
    run_id: str,
    logger: TestLogger,
) -> Dict[str, Any]:
    logger.info(f"Run {run_id} started; config={config_path or 'config/config.yaml'}")
    scripted = framework.scenario is not None
    if scripted:
        logger.info(f"Scripted run: scenario '{framework.scenario.name}' (no emulators)")
    test_suite = _run_unit_tests(logger) if include_test_suite else None
    started_at = utc_now()
    results, startup_error = _sample_all(framework, logger)

    config_tests = []
    if include_test_suite and startup_error is None:
        ports = {s["port"] for s in framework.config["ammeters"].values()}
        config_tests = run_matrix(ports)
        for test in config_tests:
            logger.info(f"Config test {test['id']}: {test['status']}")

    run_result = {
        "schema_version": 5,
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": utc_now(),
        "configuration": framework.config,
        "ammeters": results,
        "test_suite": test_suite,
        "config_tests": config_tests,
        "log_file": logger.log_path.name,
        "error": startup_error,
    }
    if scripted:
        matched = all(
            result["expectation"]["ok"] for result in results.values()
        )
        run_result["scenario"] = {
            "name": framework.scenario.name,
            "seed": framework.scenario.scenario.get("seed", 0),
            "description": framework.scenario.scenario.get("description", ""),
            "expectations_met": matched,
            "unit_tests_total": count_tests(),
        }
        # A scripted run "passes" when every device behaved as the scenario said.
        passed = matched
    else:
        passed = (
            startup_error is None
            and all(result["status"] == "passed" for result in results.values())
            and (test_suite is None or test_suite["status"] == "passed")
            and all(test["status"] == "passed" for test in config_tests)
        )
    run_result["status"] = "passed" if passed else "failed"

    logger.info(f"Run {run_id} finished: {run_result['status']}")
    output_directory = framework.config["result_management"]["output_directory"]
    result_path = save_run(run_result, output_directory)
    csv_path = save_csv(run_result, output_directory)  # first: the report links it
    report_path = generate_report(run_result, output_directory)
    print(f"Log file: {logger.log_path}")
    print(f"Run ID: {run_id}")
    print(f"JSON results: {result_path}")
    print(f"HTML report: {report_path}")
    print(f"CSV readings: {csv_path}")
    return run_result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the ammeter test campaign.")
    parser.add_argument(
        "--config",
        help="configuration file (default: config/config.yaml)",
    )
    parser.add_argument(
        "--no-suite",
        action="store_true",
        help="skip the automated tests (unit and configuration tests)",
    )
    parser.add_argument(
        "--scenario",
        help="JSON file with scripted faults and expected results; no emulators are started",
    )
    arguments = parser.parse_args()
    test_results = main(
        arguments.config,
        include_test_suite=not arguments.no_suite,
        scenario_path=arguments.scenario,
    )
    if test_results["status"] != "passed":
        raise SystemExit(1)
