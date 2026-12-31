"""CSV export of the readings (pandas).

The JSON archive stays the full record of a run (configuration, errors, status).
The CSV is the flat table of readings, one row per reading: one file for the
whole run, and one inside the report for every test that measured.
"""
import base64
from pathlib import Path
from typing import Any, Dict, List, Sequence, Union

import pandas as pd

from ..utils.config import PROJECT_ROOT


COLUMNS = (
    "run_id",
    "ammeter",
    "test",
    "cycle",
    "sample_time_seconds",
    "value",
    "status",
    "error_type",
)


def _directory(output_directory: Union[str, Path], name: str) -> Path:
    directory = Path(output_directory)
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    directory = directory / name
    directory.mkdir(parents=True, exist_ok=True)
    return directory


SANITY_TEST = "sanity run"


def _rows(
    run_id: str, ammeter: str, test: str, readings: Sequence[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    return [
        {
            "run_id": run_id,
            "ammeter": ammeter,
            "test": test,
            "cycle": reading["cycle"],
            # the report's normalized records call the time "seconds"
            "sample_time_seconds": reading.get("sample_time_seconds", reading.get("seconds")),
            "value": reading["value"],
            "status": reading["status"],
            "error_type": (reading.get("error") or {}).get("type"),
        }
        for reading in readings
    ]


def _frame(rows: List[Dict[str, Any]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=list(COLUMNS))


def readings_frame(run_result: Dict[str, Any]) -> pd.DataFrame:
    """All readings of a run, sanity runs and configuration tests, as one table."""
    run_id = run_result["run_id"]
    rows = []
    for ammeter, result in run_result["ammeters"].items():
        rows += _rows(run_id, ammeter, SANITY_TEST, result["measurements"])
    for test in run_result.get("config_tests") or []:
        if test.get("device"):
            rows += _rows(run_id, test["device"], test["name"], test.get("readings") or [])
    return _frame(rows)


def csv_data_uri(
    run_id: str, ammeter: str, test: str, readings: Sequence[Dict[str, Any]]
) -> str:
    """One test's readings as a CSV file that lives inside the HTML report."""
    text = _frame(_rows(run_id, ammeter, test, readings)).to_csv(index=False)
    return "data:text/csv;base64," + base64.b64encode(text.encode("utf-8")).decode("ascii")


def save_csv(
    run_result: Dict[str, Any], output_directory: Union[str, Path]
) -> Path:
    path = _directory(output_directory, "csv") / f"{run_result['run_id']}.csv"
    readings_frame(run_result).to_csv(path, index=False)
    return path
