import json
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union
from uuid import UUID


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _json_directory(output_directory: Union[str, Path]) -> Path:
    directory = Path(output_directory)
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    return directory / "json"


def _canonical_run_id(run_id: str) -> str:
    try:
        return str(UUID(run_id))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid run ID: {run_id!r}") from exc


def save_run(
    run_result: Dict[str, Any],
    output_directory: Union[str, Path],
) -> Path:
    run_id = _canonical_run_id(run_result.get("run_id"))
    json_directory = _json_directory(output_directory)
    json_directory.mkdir(parents=True, exist_ok=True)
    result_path = json_directory / f"{run_id}.json"
    if result_path.exists():
        raise FileExistsError(f"Results already exist for run {run_id}")

    temporary_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=json_directory,
            prefix=f".{run_id}.",
            suffix=".tmp",
            delete=False,
        ) as result_file:
            temporary_path = Path(result_file.name)
            json.dump(run_result, result_file, indent=2, allow_nan=False)
            result_file.write("\n")
            result_file.flush()
            os.fsync(result_file.fileno())
        os.replace(temporary_path, result_path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()

    return result_path


def load_run(
    run_id: str,
    output_directory: Union[str, Path],
) -> Dict[str, Any]:
    canonical_id = _canonical_run_id(run_id)
    result_path = _json_directory(output_directory) / f"{canonical_id}.json"
    with result_path.open(encoding="utf-8") as result_file:
        run_result = json.load(result_file)

    if not isinstance(run_result, dict) or run_result.get("run_id") != canonical_id:
        raise ValueError(f"Invalid archived result for run {canonical_id}")
    return run_result


def list_runs(output_directory: Union[str, Path]) -> List[Dict[str, Any]]:
    json_directory = _json_directory(output_directory)
    if not json_directory.exists():
        return []

    runs = []
    for result_path in json_directory.glob("*.json"):
        with result_path.open(encoding="utf-8") as result_file:
            run_result = json.load(result_file)
        if not isinstance(run_result, dict) or "run_id" not in run_result:
            raise ValueError(f"Invalid archived result file: {result_path}")
        run_id = _canonical_run_id(run_result["run_id"])
        if run_id != result_path.stem:
            raise ValueError(f"Run ID does not match archive filename: {result_path}")
        runs.append(run_result)

    return sorted(runs, key=lambda run: run.get("started_at", ""))


def load_runs(
    output_directory: Union[str, Path],
    run_ids: Optional[Sequence[str]] = None,
) -> List[Dict[str, Any]]:
    if run_ids is None:
        return list_runs(output_directory)
    return [load_run(run_id, output_directory) for run_id in run_ids]
