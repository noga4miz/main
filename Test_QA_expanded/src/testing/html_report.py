import math
import statistics
from datetime import datetime
import json
import re
from html import escape
from pathlib import Path
from string import Template
from typing import Any, Dict, List, Optional, Sequence, Union
from uuid import UUID

try:  # Plotly is optional: without it the report still has every table.
    import plotly.graph_objects as go
    from plotly.offline import get_plotlyjs
except ImportError:  # pragma: no cover - exercised by patching `go`
    go = None
    get_plotlyjs = None

from ..utils.config import PROJECT_ROOT
from ..utils.logger import logs_directory
from .findings import FINDINGS
from .result_store import list_runs
from .test_framework import outcome_statistics


AMMETER_ORDER = ("greenlee", "entes", "circutor")
STATISTIC_KEYS = (
    "mean",
    "median",
    "standard_deviation",
    "minimum",
    "maximum",
    "coefficient_of_variation_percent",
)
METRIC_LABELS = {
    "mean": "Mean",
    "median": "Median",
    "standard_deviation": "Std dev",
    "minimum": "Min",
    "maximum": "Max",
    "coefficient_of_variation_percent": "CV",
}
MAX_COMPARISON_RUNS = 5
TREND_WINDOW = 5
COLORS = {
    "passed": "#22c55e",
    "failed": "#ef4444",
}
# Informational only: a CV above this is flagged "high variation" in the report.
# It never changes a device's or the run's pass/fail status.
CV_WARNING_PERCENT = 100.0
ASSETS_DIRECTORY = Path(__file__).parent / "report_assets"
PLOTLY_FILE = "plotly.min.js"
EARLIER_RUN_COLORS = ("#60a5fa", "#c084fc", "#2dd4bf", "#f472b6")


def _html_directory(output_directory: Union[str, Path]) -> Path:
    directory = Path(output_directory)
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    return directory / "html"


def _run_id(run_result: Dict[str, Any]) -> str:
    try:
        return str(UUID(run_result["run_id"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("HTML report requires a valid run ID") from exc


def _checked_number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Expected a numeric report value, received {value!r}")
    if not math.isfinite(value):
        raise ValueError("Report values must be finite")
    return value


def _sampling_description(run_result: Dict[str, Any]) -> str:
    sampling = run_result.get("configuration", {}).get("testing", {}).get(
        "sampling", {}
    )
    if sampling.get("mode") == "count":
        description = (
            f"{sampling.get('measurements_count', 'N/A')} readings per ammeter"
        )
        if sampling.get("sampling_frequency_hz") is not None:
            description += f" at {sampling['sampling_frequency_hz']} Hz"
        return description
    if sampling.get("mode") == "duration":
        return (
            f"{sampling.get('total_duration_seconds', 'N/A')} seconds at "
            f"{sampling.get('sampling_frequency_hz', 'N/A')} Hz"
        )
    return "Sampling configuration unavailable"


def _report_metrics(run_result: Dict[str, Any]) -> List[str]:
    """Statistics shown in the tables: `analysis.statistical_metrics`."""
    configured = (
        run_result.get("configuration", {})
        .get("analysis", {})
        .get("statistical_metrics")
    )
    if not isinstance(configured, list):
        return list(STATISTIC_KEYS)
    return [key for key in STATISTIC_KEYS if key in configured]


def _charts_enabled(run_result: Dict[str, Any]) -> bool:
    """Graphs are drawn when `analysis.visualization` asks for them."""
    visualization = (
        run_result.get("configuration", {}).get("analysis", {}).get("visualization")
    )
    if not isinstance(visualization, dict):
        return True
    return bool(visualization.get("enabled", True))


def _comparison_limit(run_result: Dict[str, Any]) -> int:
    visualization = (
        run_result.get("configuration", {})
        .get("analysis", {})
        .get("visualization", {})
    )
    limit = visualization.get("history_runs_to_compare")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_COMPARISON_RUNS
    ):
        raise ValueError("history_runs_to_compare must be an integer in 1..5")
    return limit


def _measurement_records(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    measurements = result.get("measurements", [])
    if not isinstance(measurements, list):
        raise ValueError("Ammeter measurements must be a list")

    records = []
    for index, measurement in enumerate(measurements, start=1):
        if isinstance(measurement, dict):
            cycle = measurement.get("cycle", index)
            value = measurement.get("value")
            status = measurement.get("status")
            error = measurement.get("error")
            seconds = measurement.get("sample_time_seconds")
            if (
                isinstance(cycle, bool)
                or not isinstance(cycle, int)
                or cycle < 1
                or status not in ("passed", "failed")
            ):
                raise ValueError("Ammeter measurement has invalid status or cycle")
        else:  # archives written before per-reading outcomes existed
            cycle = index
            value = measurement
            status = "passed"
            error = None
            seconds = None

        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError("Ammeter measurement value must be finite or null")
        if status == "passed" and value is None:
            raise ValueError("A passed measurement must include a numeric value")
        records.append(
            {
                "cycle": cycle,
                "value": value,
                "status": status,
                "kind": "passed" if status == "passed" else "failed",
                "error": error,
                "seconds": seconds,
                "fault": measurement.get("scenario_fault")
                if isinstance(measurement, dict)
                else None,
            }
        )
    return records


def _passed_numeric_records(
    records: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    return [
        record
        for record in records
        if record["status"] == "passed" and record["value"] is not None
    ]


def _summary(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Counts and statistics of one run's readings for one ammeter."""
    values = [float(record["value"]) for record in _passed_numeric_records(records)]
    return {
        "attempts": len(records),
        "passed": len(values),
        "failed": sum(record["kind"] == "failed" for record in records),
        **{
            key: value
            for key, value in outcome_statistics(values, len(values)).items()
            if key in STATISTIC_KEYS
        },
    }


def _moving_average(records: Sequence[Dict[str, Any]]) -> Dict[str, List[float]]:
    """Trailing average of passed readings; early points use shorter windows."""
    xs: List[float] = []
    ys: List[float] = []
    window: List[float] = []
    for record in _passed_numeric_records(records):
        window.append(float(record["value"]))
        if len(window) > TREND_WINDOW:
            window.pop(0)
        xs.append(float(record["cycle"]))
        ys.append(statistics.mean(window))
    return {"x": xs, "y": ys}


def _format_time(value: Any) -> str:
    """Show an ISO-8601 UTC timestamp as `2026-12-17 09:16:51`."""
    if not isinstance(value, str) or not value:
        return "N/A"
    return value.replace("T", " ").split(".")[0].rstrip("Z")


def _run_label(run: Dict[str, Any]) -> str:
    started_at = _format_time(run.get("started_at", "Unknown date"))
    return f"{started_at} | {_run_id(run)[:8]}"


def _measurement_figure(
    ammeter_type: str,
    runs: Sequence[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """The Plotly figure (as JSON data) of one ammeter, or None without data/Plotly."""
    if go is None:
        return None

    figure = go.Figure()
    latest_run = runs[-1]
    for index, run in enumerate(runs[:-1]):
        records = _passed_numeric_records(
            _measurement_records(run.get("ammeters", {}).get(ammeter_type, {}))
        )
        if not records:
            continue
        color = EARLIER_RUN_COLORS[index % len(EARLIER_RUN_COLORS)]
        figure.add_trace(
            go.Scatter(
                x=[record["cycle"] for record in records],
                y=[record["value"] for record in records],
                mode="lines+markers",
                name=f"Earlier run {_run_label(run)}",
                line={"color": color, "width": 1},
                marker={"color": color, "size": 4},
                opacity=0.65,
                hovertemplate=(
                    "Cycle %{x}<br>%{y:.6f} A<extra>%{fullData.name}</extra>"
                ),
            )
        )

    records = _measurement_records(latest_run.get("ammeters", {}).get(ammeter_type, {}))
    passed = _passed_numeric_records(records)
    if not any(record["value"] is not None for record in records):
        return None

    if passed:
        figure.add_trace(
            go.Scatter(
                x=[record["cycle"] for record in passed],
                y=[record["value"] for record in passed],
                mode="lines",
                line={"color": "#717780", "width": 1},
                showlegend=False,
                hoverinfo="skip",
            )
        )
    summary = _summary(records)
    if summary["standard_deviation"] is not None and records:
        last_cycle = max(record["cycle"] for record in records)
        band_x = [1, last_cycle]
        low = summary["mean"] - summary["standard_deviation"]
        high = summary["mean"] + summary["standard_deviation"]
        figure.add_trace(
            go.Scatter(
                x=band_x, y=[low, low], mode="lines", line={"width": 0},
                showlegend=False, hoverinfo="skip",
            )
        )
        figure.add_trace(
            go.Scatter(
                x=band_x, y=[high, high], mode="lines", line={"width": 0},
                fill="tonexty", fillcolor="rgba(244,244,245,0.10)",
                name="Mean ± 1 standard deviation (passed readings)",
                hoverinfo="skip",
            )
        )
        figure.add_trace(
            go.Scatter(
                x=band_x, y=[summary["mean"]] * 2, mode="lines",
                line={"color": "#f4f4f5", "width": 1.5, "dash": "dash"},
                name="Mean (passed readings)",
                hovertemplate="Mean %{y:.6f} A<extra></extra>",
            )
        )
    if len(passed) >= 2:
        average = _moving_average(records)
        figure.add_trace(
            go.Scatter(
                x=average["x"], y=average["y"], mode="lines",
                line={"color": "#38bdf8", "width": 2.5},
                name=f"Moving average of last {TREND_WINDOW} passed readings",
                hovertemplate="Cycle %{x}<br>Average %{y:.6f} A<extra></extra>",
            )
        )

    labels = {
        "passed": "Passed",
        "failed": "Failed",
    }
    symbols = {"passed": "circle", "failed": "x"}
    for kind in ("passed", "failed"):
        points = [
            record
            for record in records
            if record["kind"] == kind and record["value"] is not None
        ]
        if not points:
            continue
        figure.add_trace(
            go.Scatter(
                x=[record["cycle"] for record in points],
                y=[record["value"] for record in points],
                mode="markers",
                name=f"{labels[kind]} ({len(points)})",
                marker={"color": COLORS[kind], "size": 8, "symbol": symbols[kind]},
                customdata=[
                    [
                        "n/a"
                        if record["seconds"] is None
                        else f"{record['seconds']:.3f} s",
                        escape(
                            str(record["error"].get("message", ""))
                            if isinstance(record["error"], dict)
                            else ""
                        ),
                    ]
                    for record in points
                ],
                hovertemplate=(
                    "Cycle %{x} at %{customdata[0]}<br>%{y:.6f} A"
                    f"<br>{labels[kind]}"
                    "<br>%{customdata[1]}<extra></extra>"
                ),
            )
        )

    figure.update_layout(
        title=f"{ammeter_type.title()}: latest run {_run_label(latest_run)}",
        template="plotly_dark",
        paper_bgcolor="#141619",
        plot_bgcolor="#141619",
        font={"color": "#f4f4f5"},
        height=430,
        hovermode="closest",
        xaxis_title="Measurement cycle (1 = first attempt)",
        yaxis_title="Current (A)",
        xaxis={"gridcolor": "#35383d", "zerolinecolor": "#565a61"},
        yaxis={"gridcolor": "#35383d", "zerolinecolor": "#565a61"},
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.25,
            "xanchor": "left",
            "x": 0,
        },
        margin={"l": 70, "r": 24, "t": 64, "b": 125},
    )
    return json.loads(figure.to_json())


def _is_scenario(run_result: Dict[str, Any]) -> bool:
    return isinstance(run_result.get("scenario"), dict)


def _duration_seconds(run_result: Dict[str, Any]) -> Optional[float]:
    try:
        start = datetime.fromisoformat(str(run_result["started_at"]).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(run_result["finished_at"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return None
    seconds = (end - start).total_seconds()
    return seconds if seconds >= 0 else None


LOG_HIDDEN_LEVEL = " DEBUG "


def _read_log(output_directory: Union[str, Path], run_result: Dict[str, Any]) -> str:
    name = run_result.get("log_file")
    if not isinstance(name, str) or not name:
        return ""
    path = logs_directory(output_directory) / Path(name).name
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _read_log_lines(log_text: Optional[str]) -> List[str]:
    """Run log without the per-reading DEBUG lines (those are the readings)."""
    if not log_text:
        return []
    return [line for line in log_text.splitlines() if LOG_HIDDEN_LEVEL not in line[:40]]


def _device_log(lines: Sequence[str], ammeter_type: str) -> List[str]:
    """The log lines that name this ammeter: they belong to its test."""
    pattern = re.compile(rf"\b{re.escape(ammeter_type)}\b", re.IGNORECASE)
    return [line for line in lines if pattern.search(line)]


def _statistics_payload(summary: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("attempts", "passed", "failed", *STATISTIC_KEYS)
    for key in STATISTIC_KEYS:
        if summary[key] is not None:
            _checked_number(summary[key])
    return {key: summary[key] for key in keys}


def _expectation_payload(result: Dict[str, Any]) -> List[Dict[str, Any]]:
    expectation = result.get("expectation")
    if not isinstance(expectation, dict):
        return []
    return [
        {
            "name": str(check["name"]),
            "ok": bool(check["ok"]),
            "expected": str(check["expected"]),
            "actual": str(check["actual"]),
        }
        for check in expectation.get("checks", [])
    ]


def _measurement_test(
    ammeter_type: str,
    result: Dict[str, Any],
    runs: Sequence[Dict[str, Any]],
    log_lines: Sequence[str],
    charts: bool,
) -> Dict[str, Any]:
    """One ammeter's measurement run, shown as a test case with its attachments."""
    config = runs[-1].get("configuration", {}).get("ammeters", {}).get(ammeter_type, {})
    records = _measurement_records(result)
    sampling = result.get("sampling", {})
    error = result.get("error")
    history = []
    for run in reversed(runs):
        other = run.get("ammeters", {}).get(ammeter_type)
        if other is not None:
            history.append(
                {
                    "label": _run_label(run),
                    "latest": run is runs[-1],
                    "stats": _statistics_payload(_summary(_measurement_records(other))),
                }
            )
    return {
        "id": f"measurement-{ammeter_type}",
        "kind": "measurement",
        "device": ammeter_type,
        "name": f"{ammeter_type.title()}: measurement run",
        "status": str(result.get("status", "unknown")).lower(),
        "duration": _checked_number(sampling["elapsed_seconds"])
        if sampling.get("elapsed_seconds") is not None
        else None,
        "port": config.get("port"),
        "range": config.get("current_range_a"),
        "command": config.get("command"),
        "sampling": {
            "mode": sampling.get("mode"),
            "attempts": sampling.get("attempted_count"),
            "frequency_hz": sampling.get("sampling_frequency_hz"),
            "measured_rate_hz": sampling.get("actual_sampling_frequency_hz"),
            "stopped_early": bool(sampling.get("stopped_early")),
        },
        "error": str(error.get("message", "Unknown error")) if isinstance(error, dict) else None,
        "stats": _statistics_payload(_summary(records)),
        "readings": [
            {
                "cycle": record["cycle"],
                "value": record["value"],
                "status": record["status"],
                "seconds": record["seconds"],
                "fault": record["fault"],
                "error": str(record["error"].get("message", ""))
                if isinstance(record["error"], dict)
                else None,
            }
            for record in records
        ],
        "expectation": _expectation_payload(result),
        "figure": _measurement_figure(ammeter_type, runs) if charts else None,
        "history": history,
        "log": list(log_lines),
    }


def _unit_tests_payload(run_result: Dict[str, Any]) -> Dict[str, Any]:
    suite = run_result.get("test_suite")
    if _is_scenario(run_result) or not isinstance(suite, dict):
        return {"ran": False, "tests": [], "requirements": {}}
    requirements = {
        key: entry["title"] for key, entry in suite.get("by_requirement", {}).items()
    }
    tests = []
    for test in suite.get("tests", []):
        requirement = test.get("requirement") or "other"
        tests.append(
            {
                "id": str(test.get("id", "")),
                "kind": "unit",
                "name": str(test.get("description", "")),
                "method": str(test.get("name", "")),
                "group": str(test.get("group", "")),
                "requirement": requirement,
                "requirement_title": requirements.get(requirement, ""),
                "status": str(test.get("status", "unknown")),
                "duration": test.get("duration_seconds"),
                "message": test.get("message"),
                "devices": test.get("devices") or {},
            }
        )
    return {
        "ran": True,
        "status": suite.get("status"),
        "duration": suite.get("duration_seconds"),
        "requirements": requirements,
        "tests": tests,
    }


def build_report_data(
    run_result: Dict[str, Any],
    selected_runs: Sequence[Dict[str, Any]],
    log_text: Optional[str],
    json_href: Optional[str],
) -> Dict[str, Any]:
    """Everything the report page shows, as plain JSON-able data."""
    scenario = run_result.get("scenario")
    log_lines = _read_log_lines(log_text)
    charts = _charts_enabled(run_result)
    measurements = []
    for ammeter_type in AMMETER_ORDER:
        result = run_result.get("ammeters", {}).get(ammeter_type)
        if result is not None:
            measurements.append(
                _measurement_test(
                    ammeter_type, result, selected_runs, _device_log(log_lines, ammeter_type), charts
                )
            )
    error = run_result.get("error")
    # Precision (repeatability), lowest coefficient of variation first. It is not
    # accuracy: that would need a trusted reference measurement.
    consistency = sorted(
        (
            {"device": m["device"], "cv": m["stats"]["coefficient_of_variation_percent"]}
            for m in measurements
            if m["stats"]["coefficient_of_variation_percent"] is not None
        ),
        key=lambda entry: entry["cv"],
    )
    return {
        "run": {
            "id": _run_id(run_result),
            "status": str(run_result.get("status", "unknown")).lower(),
            "started": _format_time(run_result.get("started_at")),
            "finished": _format_time(run_result.get("finished_at")),
            "duration_seconds": _duration_seconds(run_result),
            "sampling_plan": _sampling_description(run_result),
            "runs_in_graphs": len(selected_runs),
            "log_file": run_result.get("log_file") or None,
            "json_href": json_href,
            "error": str(error.get("message", "Unknown error")) if isinstance(error, dict) else None,
            "scenario": {
                "name": str(scenario.get("name", "")),
                "seed": scenario.get("seed", 0),
                "description": str(scenario.get("description") or ""),
                "expectations_met": scenario.get("expectations_met"),
                "unit_tests_total": scenario.get("unit_tests_total"),
            }
            if isinstance(scenario, dict)
            else None,
        },
        "measurements": measurements,
        "unit_tests": _unit_tests_payload(run_result),
        "log": log_lines,
        "findings": FINDINGS,
        "consistency": consistency,
        "settings": {
            "metrics": [
                {"key": key, "label": METRIC_LABELS[key]} for key in _report_metrics(run_result)
            ],
            "cv_warning_percent": CV_WARNING_PERCENT,
            "trend_window": TREND_WINDOW,
            "charts": charts,
            "plotly": go is not None,
        },
    }


def _json_for_html(data: Any) -> str:
    return json.dumps(data, allow_nan=False).replace("<", "\\u003c")


def _asset(name: str) -> str:
    return (ASSETS_DIRECTORY / name).read_text(encoding="utf-8")


def render_run_report(
    run_result: Dict[str, Any],
    comparison_runs: Optional[Sequence[Dict[str, Any]]] = None,
    log_text: Optional[str] = None,
    json_href: Optional[str] = None,
) -> str:
    run_id = _run_id(run_result)
    comparison_by_id = {_run_id(run): run for run in comparison_runs or []}
    comparison_by_id.pop(run_id, None)
    other_runs = sorted(
        comparison_by_id.values(), key=lambda run: str(run.get("started_at", ""))
    )
    selected_runs = other_runs[-(MAX_COMPARISON_RUNS - 1) :] + [run_result]
    data = build_report_data(run_result, selected_runs, log_text, json_href)
    scenario = _is_scenario(run_result)
    body = Template(_asset("report.html")).substitute(
        translation=_translation_widget(run_result),
        run_short=escape(run_id[:8]),
        data=_json_for_html(data),
    )
    return _page(
        f"Ammeter run {run_id}",
        "scenario" if scenario else "",
        body,
        with_plotly=data["settings"]["charts"] and go is not None,
    )


TRANSLATION_WIDGET = """
<div id="google_translate_element" translate="no"></div>
<script>
function googleTranslateElementInit() {
  new google.translate.TranslateElement(
    {pageLanguage: "en", autoDisplay: false}, "google_translate_element");
}
</script>
<script src="https://translate.google.com/translate_a/element.js?cb=googleTranslateElementInit"></script>
"""


def _translation_widget(run_result: Dict[str, Any]) -> str:
    """Optional language picker (Google Website Translator), off by default.

    It needs internet and sends the page text to Google when a language is
    chosen. Without it the browser's own "Translate page" still works, because
    the page declares `lang="en"` and marks code and charts `translate="no"`.
    """
    analysis = run_result.get("configuration", {}).get("analysis", {})
    return TRANSLATION_WIDGET if analysis.get("translation_widget") is True else ""


def _page(title: str, theme: str, body: str, with_plotly: bool = False) -> str:
    # The charts library is a shared file next to the report, not copied into
    # every report: see `generate_report`. If it is missing, a notice appears.
    plotly_script = (
        f'<script src="{PLOTLY_FILE}" '
        "onerror=\"document.body.classList.add('no-plotly')\"></script>"
        if with_plotly
        else ""
    )
    return Template(_asset("page.html")).substitute(
        title=escape(title),
        theme=escape(theme),
        css=_asset("report.css"),
        js=_asset("report.js"),
        plotly_script=plotly_script,
        badge=(
            '<div class="scenario-badge" translate="no">Scenario run</div>'
            if theme == "scenario"
            else ""
        ),
        body=body,
    )


def _write_plotly(html_directory: Path) -> None:
    """Write the offline charts library once; every report in the folder shares it."""
    if get_plotlyjs is None:
        return
    library = get_plotlyjs()
    target = html_directory / PLOTLY_FILE
    if not target.is_file() or target.read_text(encoding="utf-8") != library:
        target.write_text(library, encoding="utf-8")


def generate_report(
    run_result: Dict[str, Any],
    output_directory: Union[str, Path],
) -> Path:
    run_id = _run_id(run_result)
    comparison_limit = _comparison_limit(run_result)
    scripted = _is_scenario(run_result)
    previous_runs = [
        run
        for run in list_runs(output_directory)
        if _run_id(run) != run_id and not scripted and not _is_scenario(run)
    ]
    previous_runs.sort(key=lambda run: str(run.get("started_at", "")))
    selected_previous = (
        previous_runs[-(comparison_limit - 1) :] if comparison_limit > 1 else []
    )
    comparison_runs = selected_previous + [run_result]

    html_directory = _html_directory(output_directory)
    html_directory.mkdir(parents=True, exist_ok=True)
    report_path = html_directory / ("latest_scenario.html" if scripted else "latest.html")
    json_file = html_directory.parent / "json" / f"{run_id}.json"
    report_path.write_text(
        render_run_report(
            run_result,
            comparison_runs,
            _read_log(output_directory, run_result),
            json_href=f"../json/{json_file.name}" if json_file.is_file() else None,
        ),
        encoding="utf-8",
    )
    if _charts_enabled(run_result):
        _write_plotly(html_directory)
    return report_path
