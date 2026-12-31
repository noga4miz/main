"""CSV export of the readings (pandas).

The JSON archive stays the full record of a run (configuration, errors, status).
The CSV is the flat table of its readings, one row per reading.
"""
from pathlib import Path
from typing import Any, Dict, Union

import pandas as pd

from ..utils.config import PROJECT_ROOT


COLUMNS = (
    "run_id",
    "ammeter",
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


def readings_frame(run_result: Dict[str, Any]) -> pd.DataFrame:
    """All readings of a run as one table."""
    rows = [
        {
            "run_id": run_result["run_id"],
            "ammeter": ammeter,
            "cycle": reading["cycle"],
            "sample_time_seconds": reading["sample_time_seconds"],
            "value": reading["value"],
            "status": reading["status"],
            "error_type": (reading["error"] or {}).get("type"),
        }
        for ammeter, result in run_result["ammeters"].items()
        for reading in result["measurements"]
    ]
    return pd.DataFrame(rows, columns=list(COLUMNS))


def save_csv(
    run_result: Dict[str, Any], output_directory: Union[str, Path]
) -> Path:
    path = _directory(output_directory, "csv") / f"{run_result['run_id']}.csv"
    readings_frame(run_result).to_csv(path, index=False)
    return path
