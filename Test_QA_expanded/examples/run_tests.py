import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Union
from uuid import uuid4

from main import start_emulator_fleet
from src.testing.fault_injection import FaultController
from src.testing.html_report import generate_report
from src.testing.result_store import save_run
from src.testing.suite_runner import run_suite
from src.testing.test_framework import AmmeterTestFramework
from src.utils.logger import TestLogger


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def main(
    config_path: Optional[Union[str, Path]] = None,
    include_test_suite: bool = False,
) -> Dict[str, Any]:
    framework = AmmeterTestFramework(config_path)
    run_id = str(uuid4())
    logger = TestLogger(
        run_id, framework.config["result_management"]["output_directory"]
    )
    framework.logger = logger
    try:
        return _run(framework, config_path, include_test_suite, run_id, logger)
    finally:
        logger.close()


def _run(
    framework: Any,
    config_path: Optional[Union[str, Path]],
    include_test_suite: bool,
    run_id: str,
    logger: TestLogger,
) -> Dict[str, Any]:
    logger.info(f"Run {run_id} started; config={config_path or 'config/config.yaml'}")
    test_suite = None
    if include_test_suite:
        test_suite = run_suite()
        print(
            f"Automated tests: {test_suite['passed']} passed, "
            f"{test_suite['failed']} failed, {test_suite['skipped']} skipped "
            f"(of {test_suite['total']})"
        )
        logger.info(
            f"Unit tests: {test_suite['passed']} passed, "
            f"{test_suite['failed']} failed, {test_suite['skipped']} skipped"
        )
        for test in test_suite["tests"]:
            if test["status"] == "failed":
                print(f"  FAILED {test['id']}")
                logger.error(f"Unit test failed: {test['id']}")
    started_at = _utc_now()
    results = {}
    startup_error = None

    fleet = {}
    try:
        fleet = start_emulator_fleet(framework.config)
        framework.fault_controller = FaultController(
            fleet,
            framework.config["testing"].get("request_timeout_seconds", 5.0),
            {
                name: settings["current_range_a"]
                for name, settings in framework.config["ammeters"].items()
            },
        )
    except (OSError, ValueError) as exc:
        startup_error = {
            "type": type(exc).__name__,
            "message": str(exc),
        }
        logger.error(f"Emulator startup failed: {exc}")

    if startup_error is None:
        for ammeter_type in framework.config["ammeters"]:
            result = framework.run_test(ammeter_type)
            results[ammeter_type] = result
            sampling = result["sampling"]
            print(
                f"{ammeter_type.title()}: {result['status'].upper()} "
                f"({sampling['attempted_count']} attempts, "
                f"{sampling['collected_count']} numeric readings)"
            )
            for outcome in ("passed", "failed"):
                statistics = result["statistics"][outcome]
                print(
                    f"  {outcome.title()}: {statistics['count']} "
                    f"({statistics['numeric_count']} numeric)"
                )
                if statistics["numeric_count"]:
                    for name in (
                        "mean",
                        "median",
                        "standard_deviation",
                        "minimum",
                        "maximum",
                    ):
                        value = statistics[name]
                        formatted = "N/A" if value is None else f"{value:.6f} A"
                        print(f"    {name.replace('_', ' ').title()}: {formatted}")
            failed_measurements = [
                measurement
                for measurement in result["measurements"]
                if measurement["error"] is not None
            ]
            for measurement in failed_measurements[:3]:
                injected = measurement.get("injected_fault")
                print(
                    f"  Cycle {measurement['cycle']} failed"
                    + (f" (injected: {injected})" if injected else "")
                    + f": {measurement['error']['message']}"
                )
            if len(failed_measurements) > 3:
                print(f"  ... and {len(failed_measurements) - 3} more failures")
            if result["error"] is not None:
                print(f"  Error: {result['error']['message']}")

    run_result = {
        "schema_version": 4,
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": _utc_now(),
        "status": (
            "passed"
            if startup_error is None
            and all(result["status"] == "passed" for result in results.values())
            and (test_suite is None or test_suite["status"] == "passed")
            else "failed"
        ),
        "configuration": framework.config,
        "ammeters": results,
        "test_suite": test_suite,
        "log_file": logger.log_path.name,
        "error": startup_error,
    }
    result_path = save_run(
        run_result,
        framework.config["result_management"]["output_directory"],
    )
    report_path = generate_report(
        run_result,
        framework.config["result_management"]["output_directory"],
    )
    logger.info(f"Run {run_id} finished: {run_result['status']}")
    print(f"Log file: {logger.log_path}")
    print(f"Run ID: {run_id}")
    print(f"JSON results: {result_path}")
    print(f"HTML report: {report_path}")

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
        help="skip running the automated unit tests before the campaign",
    )
    arguments = parser.parse_args()
    test_results = main(arguments.config, include_test_suite=not arguments.no_suite)
    if test_results["status"] != "passed":
        raise SystemExit(1)
