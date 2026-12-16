from math import isfinite
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Union

import yaml

AMMETER_TYPES = ("greenlee", "entes", "circutor")
REQUIRED_METRICS = {
    "mean",
    "median",
    "standard_deviation",
    "minimum",
    "maximum",
}
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "config.yaml"


def _require_mapping(value: Any, name: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"Configuration section '{name}' must be a mapping")
    return value


def _require_positive_number(value: Any, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Configuration value '{name}' must be a positive number")
    if not isfinite(value) or value <= 0:
        raise ValueError(f"Configuration value '{name}' must be a positive number")


def validate_config(config: Dict[str, Any]) -> None:
    testing = _require_mapping(config.get("testing"), "testing")
    sampling = _require_mapping(testing.get("sampling"), "testing.sampling")
    mode = sampling.get("mode")

    if mode == "count":
        count = sampling.get("measurements_count")
        if isinstance(count, bool) or not isinstance(count, int) or count < 2:
            raise ValueError(
                "testing.sampling.measurements_count must be an integer of at least 2 "
                "in count mode"
            )
        if sampling.get("total_duration_seconds") is not None:
            raise ValueError(
                "Count mode cannot also define total_duration_seconds; "
                "the duration follows from the count and the frequency"
            )
        if sampling.get("sampling_frequency_hz") is not None:
            _require_positive_number(
                sampling["sampling_frequency_hz"],
                "testing.sampling.sampling_frequency_hz",
            )
    elif mode == "duration":
        if sampling.get("measurements_count") is not None:
            raise ValueError(
                "Duration mode cannot also define measurements_count"
            )
        _require_positive_number(
            sampling.get("total_duration_seconds"),
            "testing.sampling.total_duration_seconds",
        )
        _require_positive_number(
            sampling.get("sampling_frequency_hz"),
            "testing.sampling.sampling_frequency_hz",
        )
    else:
        raise ValueError("testing.sampling.mode must be 'count' or 'duration'")

    error_simulation = _require_mapping(
        testing.get(
            "error_simulation",
            {"enabled": False, "failures_per_ammeter": 0},
        ),
        "testing.error_simulation",
    )
    if not isinstance(error_simulation.get("enabled"), bool):
        raise ValueError("testing.error_simulation.enabled must be a boolean")
    failures_per_ammeter = error_simulation.get("failures_per_ammeter")
    if (
        isinstance(failures_per_ammeter, bool)
        or not isinstance(failures_per_ammeter, int)
        or failures_per_ammeter < 0
    ):
        raise ValueError(
            "testing.error_simulation.failures_per_ammeter must be a "
            "non-negative integer"
        )

    ammeters = _require_mapping(config.get("ammeters"), "ammeters")
    missing_ammeters = set(AMMETER_TYPES).difference(ammeters)
    if missing_ammeters:
        names = ", ".join(sorted(missing_ammeters))
        raise ValueError(f"Missing ammeter configuration(s): {names}")

    for ammeter_type in AMMETER_TYPES:
        settings = _require_mapping(
            ammeters[ammeter_type], f"ammeters.{ammeter_type}"
        )
        port = settings.get("port")
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError(f"ammeters.{ammeter_type}.port must be in 1..65535")
        command = settings.get("command")
        if not isinstance(command, str) or not command.strip():
            raise ValueError(f"ammeters.{ammeter_type}.command must be non-empty")
        current_range = settings.get("current_range_a")
        if (
            not isinstance(current_range, list)
            or len(current_range) != 2
            or any(
                isinstance(bound, bool)
                or not isinstance(bound, (int, float))
                or not isfinite(bound)
                for bound in current_range
            )
            or current_range[0] >= current_range[1]
        ):
            raise ValueError(
                f"ammeters.{ammeter_type}.current_range_a must contain "
                "two increasing finite numbers"
            )

    analysis = _require_mapping(config.get("analysis"), "analysis")
    metrics = analysis.get("statistical_metrics")
    if (
        not isinstance(metrics, list)
        or not all(isinstance(metric, str) for metric in metrics)
        or not REQUIRED_METRICS.issubset(metrics)
    ):
        raise ValueError(
            "analysis.statistical_metrics must include all required metrics"
        )

    visualization = _require_mapping(
        analysis.get("visualization"), "analysis.visualization"
    )
    if not isinstance(visualization.get("enabled"), bool):
        raise ValueError("analysis.visualization.enabled must be a boolean")
    plot_types = visualization.get("plot_types")
    if not isinstance(plot_types, list):
        raise ValueError("analysis.visualization.plot_types must be a list")
    if visualization["enabled"] and "measurements_by_sample" not in plot_types:
        raise ValueError(
            "Enabled visualization must include 'measurements_by_sample'"
        )
    history_runs = visualization.get("history_runs_to_compare")
    if (
        isinstance(history_runs, bool)
        or not isinstance(history_runs, int)
        or not 1 <= history_runs <= 5
    ):
        raise ValueError(
            "analysis.visualization.history_runs_to_compare must be an integer "
            "in 1..5"
        )

    result_management = _require_mapping(
        config.get("result_management"), "result_management"
    )
    output_directory = result_management.get("output_directory")
    if not isinstance(output_directory, str) or not output_directory.strip():
        raise ValueError("result_management.output_directory must be non-empty")


def load_config(
    config_path: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    path = Path(config_path) if config_path is not None else DEFAULT_CONFIG_PATH
    if not path.is_absolute():
        path = Path.cwd() / path

    with path.open(encoding="utf-8") as config_file:
        config = yaml.safe_load(config_file)

    if not isinstance(config, dict):
        raise ValueError(f"Configuration file '{path}' must contain a YAML mapping")

    validate_config(config)
    return config
