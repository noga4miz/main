"""Create a modified copy of an archived run, to see how the report shows it.

The original archive is never changed. The copy gets a new run ID, is labelled
as derived, and has every count, statistic and status recomputed with the same
rules the framework uses.
"""
import copy
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Sequence
from uuid import uuid4

from .faults import fault_outcome, range_error
from .test_framework import finalize_result


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _split(spec: str, label: str) -> List[str]:
    parts = spec.split(":")
    if not 3 <= len(parts) <= 4 or not all(parts):
        raise ValueError(f"{label} must look like ammeter:cycle:value, got {spec!r}")
    if len(parts) == 4 and label != "A fault":
        raise ValueError(f"{label} takes exactly three parts, got {spec!r}")
    return parts


def _find_reading(
    run: Dict[str, Any], ammeter: str, cycle_text: str
) -> Dict[str, Any]:
    result = run.get("ammeters", {}).get(ammeter)
    if result is None:
        raise ValueError(f"The run has no ammeter '{ammeter}'")
    try:
        cycle = int(cycle_text)
    except ValueError as exc:
        raise ValueError(f"Cycle must be a whole number, got {cycle_text!r}") from exc
    for reading in result.get("measurements", []):
        if isinstance(reading, dict) and reading.get("cycle") == cycle:
            return reading
    raise ValueError(
        f"{ammeter} has no reading at cycle {cycle} "
        "(archives from before schema 2 cannot be edited)"
    )


def mutate_run(
    run: Dict[str, Any],
    faults: Sequence[str] = (),
    values: Sequence[str] = (),
) -> Dict[str, Any]:
    """Return a new run with the requested edits applied.

    `faults` are `ammeter:cycle:kind` (a real failure, as if the device had
    failed) or `ammeter:cycle:kind:injected` (labelled as an injected fault,
    which is shown as simulated and does not fail the device). `values` are
    `ammeter:cycle:amps` replacements.
    """
    if not faults and not values:
        raise ValueError("Give at least one fault or value change")
    edited = copy.deepcopy(run)
    configuration = edited.get("configuration", {}).get("ammeters", {})
    touched = set()

    for spec in values:
        ammeter, cycle, text = _split(spec, "A value change")[:3]
        try:
            value = float(text)
        except ValueError as exc:
            raise ValueError(f"Value must be a number, got {text!r}") from exc
        if not math.isfinite(value):
            raise ValueError("Value must be a finite number")
        reading = _find_reading(edited, ammeter, cycle)
        lower, upper = configuration[ammeter]["current_range_a"]
        reading["value"] = value
        reading.pop("injected_fault", None)
        if lower <= value <= upper:
            reading.update(status="passed", error=None)
        else:
            reading.update(status="failed", error=range_error(value, lower, upper))
        touched.add(ammeter)

    for spec in faults:
        parts = _split(spec, "A fault")
        ammeter, cycle, kind = parts[:3]
        injected = len(parts) == 4
        if injected and parts[3] != "injected":
            raise ValueError(f"A fault's optional fourth part is 'injected', got {parts[3]!r}")
        reading = _find_reading(edited, ammeter, cycle)
        settings = configuration[ammeter]
        outcome = fault_outcome(
            kind,
            settings["port"],
            tuple(settings["current_range_a"]),
            reading.get("value"),
        )
        reading.update(status="failed", **outcome)
        reading.pop("injected_fault", None)
        if injected:
            reading["injected_fault"] = kind
        touched.add(ammeter)

    for ammeter in touched:
        result = edited["ammeters"][ammeter]
        injected_readings = [
            {"cycle": item["cycle"], "fault": item["injected_fault"]}
            for item in result["measurements"]
            if item.get("injected_fault")
        ]
        simulation = result.setdefault("error_simulation", {})
        simulation["injected_failure_count"] = len(injected_readings)
        simulation["injected"] = injected_readings
        result["status"] = "passed"
        result["error"] = None
        finalize_result(result)

    suite = edited.get("test_suite")
    edited["status"] = (
        "passed"
        if edited.get("error") is None
        and all(item["status"] == "passed" for item in edited["ammeters"].values())
        and (not isinstance(suite, dict) or suite.get("status") == "passed")
        else "failed"
    )
    now = _utc_now()
    edited.update(
        run_id=str(uuid4()),
        started_at=now,
        finished_at=now,
        derived_from={
            "run_id": run["run_id"],
            "modifications": [f"fault {spec}" for spec in faults]
            + [f"value {spec}" for spec in values],
        },
    )
    return edited
