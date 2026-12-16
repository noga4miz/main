import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Union
from uuid import uuid4

from main import start_emulators
from src.testing.html_report import generate_report
from src.testing.result_store import save_run
from src.testing.test_framework import AmmeterTestFramework


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def main(config_path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    framework = AmmeterTestFramework(config_path)
    run_id = str(uuid4())
    started_at = _utc_now()
    results = {}
    startup_error = None

    try:
        start_emulators(framework.config)
    except (OSError, ValueError) as exc:
        startup_error = {
            "type": type(exc).__name__,
            "message": str(exc),
        }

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
                print(
                    f"  Cycle {measurement['cycle']} failed: "
                    f"{measurement['error']['message']}"
                )
            if len(failed_measurements) > 3:
                print(f"  ... and {len(failed_measurements) - 3} more failures")
            if result["error"] is not None:
                print(f"  Error: {result['error']['message']}")

    run_result = {
        "schema_version": 2,
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": _utc_now(),
        "status": (
            "passed"
            if startup_error is None
            and all(result["status"] == "passed" for result in results.values())
            else "failed"
        ),
        "configuration": framework.config,
        "ammeters": results,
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
    test_results = main(parser.parse_args().config)
    if test_results["status"] != "passed":
        raise SystemExit(1)
