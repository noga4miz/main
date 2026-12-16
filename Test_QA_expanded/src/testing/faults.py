"""Catalog of measurement faults and the error each one produces.

The messages mirror what `Ammeters.client` and the framework report for the
same real problem, so an edited archive looks like a genuine failing run.
"""
from typing import Any, Dict, Optional, Tuple

# Legacy marker from older archives, where a valid reading was relabelled as
# failed after sampling. New runs inject real faults (see `injected_fault`).
SIMULATED_FAILURE = "SimulatedMeasurementFailure"

FAULT_KINDS = {
    "connection_error": "the device is switched off (connection refused)",
    "timeout": "the device does not answer in time",
    "empty_response": "the device closes the connection without data",
    "invalid_response": "a reply that is not a number",
    "out_of_range": "a number outside the configured current range",
}


def is_simulated(measurement: Any) -> bool:
    """True if a reading's failure was injected on purpose, not a real fault."""
    if not isinstance(measurement, dict):
        return False
    error = measurement.get("error")
    return bool(measurement.get("injected_fault")) or (
        isinstance(error, dict) and error.get("type") == SIMULATED_FAILURE
    )


def fault_outcome(
    kind: str,
    port: int,
    current_range: Tuple[float, float],
    value: Optional[float] = None,
) -> Dict[str, Any]:
    """Return the `value` and `error` a reading has when `kind` happens."""
    if kind not in FAULT_KINDS:
        raise ValueError(
            f"Unknown fault '{kind}'. Choose one of: {', '.join(FAULT_KINDS)}"
        )
    lower, upper = current_range
    if kind == "timeout":
        return {"value": None, "error": {"type": "TimeoutError", "message": "timed out"}}
    if kind == "connection_error":
        return {
            "value": None,
            "error": {
                "type": "ConnectionRefusedError",
                "message": "[Errno 111] Connection refused",
            },
        }
    if kind == "empty_response":
        return {
            "value": None,
            "error": {
                "type": "ConnectionError",
                "message": f"Ammeter on port {port} returned no data",
            },
        }
    if kind == "invalid_response":
        return {
            "value": None,
            "error": {
                "type": "ValueError",
                "message": (
                    f"Ammeter on port {port} returned an invalid measurement: "
                    "b'ERROR: unsupported command'"
                ),
            },
        }
    if value is None or lower <= value <= upper:
        value = upper * 1.5
    return {"value": value, "error": range_error(value, lower, upper)}


def range_error(value: float, lower: float, upper: float) -> Dict[str, Any]:
    return {
        "type": "ValueError",
        "message": (
            f"Measurement {value} A is outside the configured range "
            f"{lower}..{upper} A"
        ),
    }
