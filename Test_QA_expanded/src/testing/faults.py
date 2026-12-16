"""Catalog of measurement faults and the error each one produces.

The messages mirror what `Ammeters.client` and the framework report for the
same real problem, so an edited archive looks like a genuine failing run.
"""
from typing import Any, Dict, Optional, Tuple

SIMULATED_FAILURE = "SimulatedMeasurementFailure"

FAULT_KINDS = {
    "timeout": "no answer within the client timeout",
    "connection_error": "connection refused (device not listening)",
    "empty_response": "the device closed the connection without data",
    "invalid_response": "a reply that is not a number",
    "out_of_range": "a number outside the configured current range",
    "simulated": "a valid reading deliberately marked failed",
}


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
    if kind == "out_of_range":
        if value is None or lower <= value <= upper:
            value = upper * 1.5
        return {"value": value, "error": range_error(value, lower, upper)}
    return {"value": value, "error": {"type": SIMULATED_FAILURE, "message": ""}}


def range_error(value: float, lower: float, upper: float) -> Dict[str, Any]:
    return {
        "type": "ValueError",
        "message": (
            f"Measurement {value} A is outside the configured range "
            f"{lower}..{upper} A"
        ),
    }
