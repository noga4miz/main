import math
import random
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from Ammeters.client import request_current_from_ammeter

from ..utils.config import load_config
from .fault_injection import FaultController, build_fault_plan
from .faults import is_simulated


def calculate_statistics(measurements: List[float]) -> Dict[str, Any]:
    if len(measurements) < 2:
        raise ValueError("At least two measurements are required for statistics")

    mean = statistics.mean(measurements)
    deviation = statistics.stdev(measurements)
    return {
        "mean": mean,
        "median": statistics.median(measurements),
        "standard_deviation": deviation,
        "minimum": min(measurements),
        "maximum": max(measurements),
        # Spread relative to the average: comparable between ammeters whose
        # currents differ by orders of magnitude. Lower means more consistent.
        "coefficient_of_variation_percent": (
            abs(deviation / mean) * 100 if mean else None
        ),
    }


def outcome_statistics(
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
        "coefficient_of_variation_percent": None,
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
        "passed": outcome_statistics(
            passed_measurements,
            sum(
                measurement["status"] == "passed"
                for measurement in measurements
            ),
        ),
        "failed": outcome_statistics(
            failed_measurements,
            sum(
                measurement["status"] == "failed"
                for measurement in measurements
            ),
        ),
    }

    if len(passed_measurements) < 2:
        result["status"] = "failed"
        if result["error"] is None:
            result["error"] = {
                "type": "InsufficientMeasurements",
                "message": "At least two valid measurements are required",
            }
    elif any(
        measurement["status"] == "failed"
        and not is_simulated(measurement)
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
        fault_controller: Optional[FaultController] = None,
    ):
        self.config = load_config(config_path)
        self.logger = logger
        self.fault_controller = fault_controller
        configured_seed = self.config["testing"].get("error_simulation", {}).get("seed")
        # Recorded in every result, so a random fault plan can be repeated.
        self.fault_seed = (
            configured_seed
            if configured_seed is not None
            else random.randrange(2**32)
        )

    def _log(self, level: str, message: str) -> None:
        if self.logger is not None:
            getattr(self.logger, level)(message)

    def _fault_plan(
        self,
        ammeter_type: str,
        requested_count: Optional[int],
        sampling: Dict[str, Any],
    ) -> Dict[int, str]:
        simulation = self.config["testing"].get("error_simulation", {})
        if not simulation.get("enabled", False):
            return {}
        if self.fault_controller is None:
            self._log(
                "warning",
                f"{ammeter_type}: error simulation is enabled but no emulator "
                "control is available; no faults are injected",
            )
            return {}
        total = (
            requested_count
            if sampling["mode"] == "count"
            else int(sampling["total_duration_seconds"] * sampling["sampling_frequency_hz"])
        )
        plan = build_fault_plan(simulation, ammeter_type, total, self.fault_seed)
        self._log("info", f"{ammeter_type}: fault plan {plan or 'empty'} (seed {self.fault_seed})")
        return plan

    def _device_unresponsive(self, result: Dict[str, Any], ammeter_type: str) -> bool:
        """Stop a run once the device has failed N requests in a row.

        Deliberately injected faults do not count: they are expected.
        """
        limit = self.config["testing"].get("max_consecutive_failures")
        if not limit:
            return False
        streak = 0
        for reading in reversed(result["measurements"]):
            if reading["status"] == "passed" or is_simulated(reading):
                break
            streak += 1
        if streak < limit:
            return False
        message = f"Stopped after {streak} consecutive failed requests"
        self._log("error", f"{ammeter_type}: {message}")
        result["sampling"]["stopped_early"] = True
        result["error"] = {"type": "DeviceUnresponsive", "message": message}
        return True

    def _requested_count(
        self, mode: str, measurements_count: Optional[int]
    ) -> Optional[int]:
        sampling = self.config["testing"]["sampling"]
        if mode != "count":
            if measurements_count is not None:
                raise ValueError(
                    "measurements_count override is only available in count mode"
                )
            return None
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
        return requested_count

    def _empty_result(
        self, ammeter_type: str, requested_count: Optional[int]
    ) -> Dict[str, Any]:
        sampling = self.config["testing"]["sampling"]
        return {
            "ammeter_type": ammeter_type,
            "status": "passed",
            "sampling": {
                "mode": sampling["mode"],
                "requested_count": requested_count,
                "total_duration_seconds": sampling["total_duration_seconds"],
                "sampling_frequency_hz": sampling["sampling_frequency_hz"],
                "collected_count": 0,
                "attempted_count": 0,
                "elapsed_seconds": 0.0,
                "actual_sampling_frequency_hz": None,
                "stopped_early": False,
            },
            "measurements": [],
            "statistics": {
                "passed": outcome_statistics([], 0),
                "failed": outcome_statistics([], 0),
            },
            "error_simulation": {
                "enabled": False,
                "configured_failures_per_ammeter": 0,
                "injected_failure_count": 0,
            },
            "error": None,
        }

    def _sample_count_mode(self, result, started, ammeter_type, requested_count, plan):
        """Take `requested_count` readings, paced by the optional frequency."""
        frequency = self.config["testing"]["sampling"]["sampling_frequency_hz"]
        interval = 1.0 / frequency if frequency else 0.0
        for index in range(requested_count):
            if interval:
                delay = started + index * interval - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
            self._collect_one(result, started, ammeter_type, plan)
            if self._device_unresponsive(result, ammeter_type):
                break

    def _sample_duration_mode(self, result, started, ammeter_type, plan):
        """Sample on an absolute schedule until the total duration has passed."""
        sampling = self.config["testing"]["sampling"]
        interval = 1.0 / sampling["sampling_frequency_hz"]
        deadline = started + sampling["total_duration_seconds"]
        next_sample = started
        while next_sample < deadline:
            delay = next_sample - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if time.monotonic() >= deadline:
                break
            self._collect_one(result, started, ammeter_type, plan)
            if self._device_unresponsive(result, ammeter_type):
                break
            next_sample += interval
            completed_at = time.monotonic()
            if next_sample < completed_at:
                # A slow request missed some cycles: skip them, do not burst.
                missed_intervals = int((completed_at - next_sample) // interval) + 1
                next_sample += missed_intervals * interval
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)

    def _record_error_simulation(
        self, result: Dict[str, Any], plan: Dict[int, str]
    ) -> None:
        simulation = self.config["testing"].get("error_simulation", {})
        enabled = simulation.get("enabled", False)
        injected = [
            {"cycle": item["cycle"], "fault": item["injected_fault"]}
            for item in result["measurements"]
            if item.get("injected_fault")
        ]
        result["error_simulation"] = {
            "enabled": enabled,
            "active": bool(plan),
            "seed": self.fault_seed if enabled else None,
            "configured_failures_per_ammeter": simulation.get(
                "failures_per_ammeter", 0
            ),
            "injected_failure_count": len(injected),
            "injected": injected,
        }

    @staticmethod
    def _record_timing(result: Dict[str, Any], started: float) -> float:
        elapsed = time.monotonic() - started
        result["sampling"]["elapsed_seconds"] = elapsed
        sample_times = [
            reading["sample_time_seconds"] for reading in result["measurements"]
        ]
        span = sample_times[-1] - sample_times[0] if len(sample_times) > 1 else 0
        if span > 0:
            result["sampling"]["actual_sampling_frequency_hz"] = (
                len(sample_times) - 1
            ) / span
        return elapsed

    def _log_outcome(self, result: Dict[str, Any], ammeter_type: str, elapsed: float):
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

    def run_test(
        self,
        ammeter_type: str,
        measurements_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        if ammeter_type not in self.config["ammeters"]:
            raise ValueError(f"Unsupported ammeter type: {ammeter_type}")

        mode = self.config["testing"]["sampling"]["mode"]
        requested_count = self._requested_count(mode, measurements_count)
        result = self._empty_result(ammeter_type, requested_count)

        settings = self.config["ammeters"][ammeter_type]
        lower_bound, upper_bound = settings["current_range_a"]
        self._log(
            "info",
            f"{ammeter_type}: sampling started "
            f"(mode={mode}, port={settings['port']}, "
            f"range={lower_bound}..{upper_bound} A)",
        )
        plan = self._fault_plan(
            ammeter_type, requested_count, self.config["testing"]["sampling"]
        )
        started = time.monotonic()
        try:
            if mode == "count":
                self._sample_count_mode(
                    result, started, ammeter_type, requested_count, plan
                )
            else:
                self._sample_duration_mode(result, started, ammeter_type, plan)
        except (OSError, ValueError) as exc:
            result["status"] = "failed"
            result["error"] = {"type": type(exc).__name__, "message": str(exc)}

        self._record_error_simulation(result, plan)
        elapsed = self._record_timing(result, started)
        finalize_result(result)
        self._log_outcome(result, ammeter_type, elapsed)
        return result

    def _collect_one(
        self,
        result: Dict[str, Any],
        started: float,
        ammeter_type: str,
        plan: Dict[int, str],
    ) -> None:
        """Request one reading, applying the planned fault for this cycle."""
        settings = self.config["ammeters"][ammeter_type]
        lower_bound, upper_bound = settings["current_range_a"]
        current = None
        error = None
        timeout = self.config["testing"].get("request_timeout_seconds", 5.0)
        cycle = len(result["measurements"]) + 1
        fault = plan.get(cycle)
        if fault:
            self._log("info", f"{ammeter_type} cycle {cycle}: injecting fault {fault}")
            self.fault_controller.apply(ammeter_type, fault)
        try:
            current = request_current_from_ammeter(
                settings["port"],
                settings["command"].encode("utf-8"),
                timeout=timeout,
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
        finally:
            if fault:
                self.fault_controller.clear(ammeter_type)

        status = "failed" if error is not None else "passed"
        if fault and error is None:
            self._log(
                "warning",
                f"{ammeter_type} cycle {cycle}: fault {fault} had no effect",
            )
        if error is None:
            self._log("debug", f"{ammeter_type} cycle {cycle}: {current} A passed")
        else:
            self._log(
                "warning",
                f"{ammeter_type} cycle {cycle} failed: "
                f"{error['type']}: {error['message']}",
            )
        sample_time = time.monotonic() - started
        reading = {
            "cycle": cycle,
            "value": current,
            "status": status,
            "sample_time_seconds": sample_time,
            "error": error,
        }
        if fault:
            reading["injected_fault"] = fault
        result["measurements"].append(reading)
