import math
import random
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ..utils.config import load_config
from .faults import SIMULATED_FAILURE
from Ammeters.client import request_current_from_ammeter


def calculate_statistics(measurements: List[float]) -> Dict[str, float]:
    if len(measurements) < 2:
        raise ValueError("At least two measurements are required for statistics")

    return {
        "mean": statistics.mean(measurements),
        "median": statistics.median(measurements),
        "standard_deviation": statistics.stdev(measurements),
        "minimum": min(measurements),
        "maximum": max(measurements),
    }


def _outcome_statistics(
    measurements: List[float],
    outcome_count: int,
) -> Dict[str, Any]:
    numeric_count = len(measurements)
    summary: Dict[str, Any] = {
        "count": outcome_count,
        "numeric_count": numeric_count,
        "mean": None,
        "median": None,
        "standard_deviation": None,
        "minimum": None,
        "maximum": None,
    }
    if numeric_count >= 2:
        summary.update(calculate_statistics(measurements))
    elif numeric_count == 1:
        value = measurements[0]
        summary.update(
            {"mean": value, "median": value, "minimum": value, "maximum": value}
        )
    return summary


def finalize_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """Derive counts, statistics, status and error from the measurements.

    Used by the framework after sampling and by the report tool after it edits
    an archived run, so both always apply the same pass/fail rules.
    """
    mode = result["sampling"]["mode"]
    requested_count = result["sampling"]["requested_count"]
    measurements = result["measurements"]
    result["sampling"]["attempted_count"] = len(measurements)
    result["sampling"]["collected_count"] = sum(
        measurement["value"] is not None for measurement in measurements
    )
    passed_measurements = [
        measurement["value"]
        for measurement in measurements
        if measurement["status"] == "passed"
    ]
    failed_measurements = [
        measurement["value"]
        for measurement in measurements
        if measurement["status"] == "failed"
        and measurement["value"] is not None
    ]
    result["statistics"] = {
        "passed": _outcome_statistics(
            passed_measurements,
            sum(
                measurement["status"] == "passed"
                for measurement in measurements
            ),
        ),
        "failed": _outcome_statistics(
            failed_measurements,
            sum(
                measurement["status"] == "failed"
                for measurement in measurements
            ),
        ),
    }

    if len(passed_measurements) < 2:
        result["status"] = "failed"
        result["error"] = {
            "type": "InsufficientMeasurements",
            "message": "At least two valid measurements are required",
        }
    elif any(
        measurement["status"] == "failed"
        and (measurement["error"] or {}).get("type") != SIMULATED_FAILURE
        for measurement in measurements
    ):
        result["status"] = "failed"

    if mode == "count" and len(measurements) != requested_count:
        result["status"] = "failed"
        if result["error"] is None:
            result["error"] = {
                "type": "IncompleteSampleSet",
                "message": (
                    f"Expected {requested_count} measurements but collected "
                    f"{len(measurements)}"
                ),
            }

    return result


class AmmeterTestFramework:
    def __init__(
        self,
        config_path: Optional[Union[str, Path]] = None,
        logger: Optional[Any] = None,
    ):
        self.config = load_config(config_path)
        self._error_random = random.Random()
        self.logger = logger

    def _log(self, level: str, message: str) -> None:
        if self.logger is not None:
            getattr(self.logger, level)(message)

    def run_test(
        self,
        ammeter_type: str,
        measurements_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        if ammeter_type not in self.config["ammeters"]:
            raise ValueError(f"Unsupported ammeter type: {ammeter_type}")

        sampling = self.config["testing"]["sampling"]
        mode = sampling["mode"]
        if mode == "count":
            requested_count = (
                measurements_count
                if measurements_count is not None
                else sampling["measurements_count"]
            )
            if (
                isinstance(requested_count, bool)
                or not isinstance(requested_count, int)
                or requested_count < 2
            ):
                raise ValueError("measurements_count must be an integer of at least 2")
        else:
            if measurements_count is not None:
                raise ValueError(
                    "measurements_count override is only available in count mode"
                )
            requested_count = None

        settings = self.config["ammeters"][ammeter_type]
        lower_bound, upper_bound = settings["current_range_a"]
        result: Dict[str, Any] = {
            "ammeter_type": ammeter_type,
            "status": "passed",
            "sampling": {
                "mode": mode,
                "requested_count": requested_count,
                "total_duration_seconds": sampling["total_duration_seconds"],
                "sampling_frequency_hz": sampling["sampling_frequency_hz"],
                "collected_count": 0,
                "attempted_count": 0,
                "elapsed_seconds": 0.0,
                "actual_sampling_frequency_hz": None,
            },
            "measurements": [],
            "sample_times_seconds": [],
            "statistics": {
                "passed": _outcome_statistics([], 0),
                "failed": _outcome_statistics([], 0),
            },
            "error_simulation": {
                "enabled": False,
                "configured_failures_per_ammeter": 0,
                "injected_failure_count": 0,
            },
            "error": None,
        }

        self._log(
            "info",
            f"{ammeter_type}: sampling started "
            f"(mode={mode}, port={settings['port']}, "
            f"range={lower_bound}..{upper_bound} A)",
        )
        started = time.monotonic()
        try:
            if mode == "count":
                frequency = sampling["sampling_frequency_hz"]
                interval = 1.0 / frequency if frequency else 0.0
                for index in range(requested_count):
                    if interval:
                        delay = started + index * interval - time.monotonic()
                        if delay > 0:
                            time.sleep(delay)
                    self._collect_one(
                        result,
                        settings,
                        started,
                        lower_bound,
                        upper_bound,
                        ammeter_type,
                    )
            else:
                duration = sampling["total_duration_seconds"]
                frequency = sampling["sampling_frequency_hz"]
                interval = 1.0 / frequency
                deadline = started + duration
                next_sample = started
                while next_sample < deadline:
                    delay = next_sample - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                    if time.monotonic() >= deadline:
                        break
                    self._collect_one(
                        result,
                        settings,
                        started,
                        lower_bound,
                        upper_bound,
                        ammeter_type,
                    )
                    next_sample += interval
                    completed_at = time.monotonic()
                    if next_sample < completed_at:
                        missed_intervals = int(
                            (completed_at - next_sample) // interval
                        ) + 1
                        next_sample += missed_intervals * interval
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(remaining)
        except (OSError, ValueError) as exc:
            result["status"] = "failed"
            result["error"] = {
                "type": type(exc).__name__,
                "message": str(exc),
            }

        simulation = self.config["testing"].get("error_simulation", {})
        configured_failures = simulation.get("failures_per_ammeter", 0)
        injected_failures = 0
        if simulation.get("enabled", False):
            eligible = [
                measurement
                for measurement in result["measurements"]
                if measurement["status"] == "passed"
            ]
            injectable_count = min(
                configured_failures,
                max(0, len(eligible) - 2),
            )
            selected = sorted(
                self._error_random.sample(eligible, injectable_count),
                key=lambda measurement: measurement["cycle"],
            )
            injected_failures = len(selected)
            for failure_number, measurement in enumerate(selected, start=1):
                self._log(
                    "info",
                    f"{ammeter_type} cycle {measurement['cycle']}: marked as "
                    f"simulated failure {failure_number} of {injected_failures}",
                )
                measurement["status"] = "failed"
                measurement["error"] = {
                    "type": SIMULATED_FAILURE,
                    "message": (
                        f"Simulated failure {failure_number} of "
                        f"{injected_failures} injected for this ammeter"
                    ),
                    "failure_number": failure_number,
                    "failure_count": injected_failures,
                }
        result["error_simulation"] = {
            "enabled": simulation.get("enabled", False),
            "configured_failures_per_ammeter": configured_failures,
            "injected_failure_count": injected_failures,
        }

        elapsed = time.monotonic() - started
        result["sampling"]["elapsed_seconds"] = elapsed
        sample_times = result["sample_times_seconds"]
        span = sample_times[-1] - sample_times[0] if len(sample_times) > 1 else 0
        if span > 0:
            result["sampling"]["actual_sampling_frequency_hz"] = (
                len(sample_times) - 1
            ) / span

        finalize_result(result)
        counts = result["statistics"]
        self._log(
            "info" if result["status"] == "passed" else "error",
            f"{ammeter_type}: {result['status']} - "
            f"{result['sampling']['attempted_count']} attempts, "
            f"{counts['passed']['count']} passed, "
            f"{counts['failed']['count']} failed in {elapsed:.3f} s"
            + (
                f" ({result['error']['type']}: {result['error']['message']})"
                if result["error"]
                else ""
            ),
        )

        return result

    def _collect_one(
        self,
        result: Dict[str, Any],
        settings: Dict[str, Any],
        started: float,
        lower_bound: float,
        upper_bound: float,
        ammeter_type: str = "",
    ) -> None:
        current = None
        error = None
        try:
            current = request_current_from_ammeter(
                settings["port"],
                settings["command"].encode("utf-8"),
            )
            if (
                isinstance(current, bool)
                or not isinstance(current, (int, float))
                or not math.isfinite(current)
            ):
                current = None
                raise ValueError("Ammeter response must be a finite number")
            if not lower_bound <= current <= upper_bound:
                error = {
                    "type": "ValueError",
                    "message": (
                        f"Measurement {current} A is outside the configured range "
                        f"{lower_bound}..{upper_bound} A"
                    ),
                }
        except (OSError, ValueError) as exc:
            error = {
                "type": type(exc).__name__,
                "message": str(exc),
            }

        status = "failed" if error is not None else "passed"
        cycle = len(result["measurements"]) + 1
        if error is None:
            self._log("debug", f"{ammeter_type} cycle {cycle}: {current} A passed")
        else:
            self._log(
                "warning",
                f"{ammeter_type} cycle {cycle} failed: "
                f"{error['type']}: {error['message']}",
            )
        sample_time = time.monotonic() - started
        result["measurements"].append(
            {
                "cycle": len(result["measurements"]) + 1,
                "value": current,
                "status": status,
                "sample_time_seconds": sample_time,
                "error": error,
            }
        )
        result["sample_times_seconds"].append(sample_time)
