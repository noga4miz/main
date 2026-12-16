import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from ..utils.config import load_config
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


class AmmeterTestFramework:
    def __init__(
        self,
        config_path: Optional[Union[str, Path]] = None,
    ):
        self.config = load_config(config_path)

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
                "elapsed_seconds": 0.0,
                "actual_sampling_frequency_hz": None,
            },
            "measurements": [],
            "sample_times_seconds": [],
            "statistics": None,
            "error": None,
        }

        started = time.monotonic()
        try:
            if mode == "count":
                for _ in range(requested_count):
                    self._collect_one(
                        result,
                        settings,
                        started,
                        lower_bound,
                        upper_bound,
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
                    )
                    next_sample += interval
                    completed_at = time.monotonic()
                    if next_sample < completed_at:
                        missed_intervals = int(
                            (completed_at - next_sample) // interval
                        ) + 1
                        next_sample += missed_intervals * interval
        except (OSError, ValueError) as exc:
            result["status"] = "failed"
            result["error"] = {
                "type": type(exc).__name__,
                "message": str(exc),
            }

        elapsed = time.monotonic() - started
        result["sampling"]["elapsed_seconds"] = elapsed
        measurements = result["measurements"]
        result["sampling"]["collected_count"] = len(measurements)
        if len(measurements) >= 2:
            result["statistics"] = calculate_statistics(measurements)
            sample_times = result["sample_times_seconds"]
            span = sample_times[-1] - sample_times[0]
            if span > 0:
                result["sampling"]["actual_sampling_frequency_hz"] = (
                    len(sample_times) - 1
                ) / span
        elif result["error"] is None:
            result["status"] = "failed"
            result["error"] = {
                "type": "InsufficientMeasurements",
                "message": "At least two valid measurements are required",
            }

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

    def _collect_one(
        self,
        result: Dict[str, Any],
        settings: Dict[str, Any],
        started: float,
        lower_bound: float,
        upper_bound: float,
    ) -> None:
        current = request_current_from_ammeter(
            settings["port"],
            settings["command"].encode("utf-8"),
        )
        if not lower_bound <= current <= upper_bound:
            raise ValueError(
                f"Measurement {current} A is outside the configured range "
                f"{lower_bound}..{upper_bound} A"
            )

        result["measurements"].append(current)
        result["sample_times_seconds"].append(time.monotonic() - started)
