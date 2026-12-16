from datetime import datetime, timezone
from typing import Any, Dict
from uuid import uuid4

from main import start_emulators
from src.testing.html_report import generate_reports
from src.testing.result_store import save_run
from src.testing.test_framework import AmmeterTestFramework


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> Dict[str, Any]:
    framework = AmmeterTestFramework()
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
                f"({sampling['collected_count']} measurements)"
            )
            if result["statistics"] is not None:
                for name, value in result["statistics"].items():
                    print(f"  {name.replace('_', ' ').title()}: {value:.6f} A")
            if result["error"] is not None:
                print(f"  Error: {result['error']['message']}")

    run_result = {
        "schema_version": 1,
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
    reports = generate_reports(
        run_result,
        framework.config["result_management"]["output_directory"],
    )
    print(f"Run ID: {run_id}")
    print(f"JSON results: {result_path}")
    print(f"HTML report: {reports['run_report']}")
    print(f"Run history: {reports['history_report']}")

    return run_result


if __name__ == "__main__":
    test_results = main()
    if test_results["status"] != "passed":
        raise SystemExit(1)
