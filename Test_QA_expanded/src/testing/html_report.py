import math
import statistics
from html import escape
from pathlib import Path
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
from .faults import is_simulated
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
    "simulated": "#f59e0b",
}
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


def _format_number(value: Any) -> str:
    if value is None:
        return "N/A"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Expected a numeric report value, received {value!r}")
    if not math.isfinite(value):
        raise ValueError("Report values must be finite")
    return f"{value:.6f}"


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


def _error_simulation_description(run_result: Dict[str, Any]) -> str:
    simulation = (
        run_result.get("configuration", {})
        .get("testing", {})
        .get("error_simulation", {})
    )
    if not simulation.get("enabled", False):
        return "Disabled"
    description = (
        f"Enabled: {_outcome_counts(run_result)['simulated']} simulated faults "
        "injected into the emulators in this run"
    )
    failure_count = simulation.get("failures_per_ammeter")
    if isinstance(failure_count, int) and not isinstance(failure_count, bool):
        description += f" (random target {failure_count} per ammeter"
        seeds = {
            result.get("error_simulation", {}).get("seed")
            for result in run_result.get("ammeters", {}).values()
        } - {None}
        if len(seeds) == 1:
            description += f", seed {seeds.pop()}"
        description += ")"
    return description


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


def _metric_headers(metrics: Sequence[str], unit: str = "") -> str:
    return "".join(
        f"<th>{METRIC_LABELS[key]}"
        + (f" ({unit})" if unit and key != "coefficient_of_variation_percent" else "")
        + "</th>"
        for key in metrics
    )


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
        simulated = status == "failed" and is_simulated(measurement)
        records.append(
            {
                "cycle": cycle,
                "value": value,
                "status": status,
                "kind": "simulated"
                if simulated
                else ("passed" if status == "passed" else "failed"),
                "error": error,
                "seconds": seconds,
                "fault": measurement.get("injected_fault")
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
        "simulated": sum(record["kind"] == "simulated" for record in records),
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


def _chart_unavailable() -> str:
    return (
        '<p class="empty">Charts are unavailable because Plotly is not '
        "installed (<code translate=\"no\">pip install plotly</code>). All numbers are in the "
        "tables.</p>"
    )


def _measurement_chart(
    ammeter_type: str,
    runs: Sequence[Dict[str, Any]],
) -> str:
    if go is None:
        return _chart_unavailable()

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
        return '<p class="empty">No numeric readings were collected for this ammeter.</p>'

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
        "failed": "Failed (real)",
        "simulated": "Failed (simulated)",
    }
    symbols = {"passed": "circle", "failed": "x", "simulated": "diamond-x"}
    for kind in ("passed", "failed", "simulated"):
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
    figure_html = figure.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"responsive": True, "displaylogo": False},
    )
    # Plotly draws its own text; machine translation would break the layout.
    return f'<figure class="chart-figure" translate="no">{figure_html}</figure>'


def _statistics_cells(summary: Dict[str, Any], metrics: Sequence[str]) -> str:
    cells = []
    for key in metrics:
        value = summary[key]
        if key == "coefficient_of_variation_percent":
            cells.append(f"<td>{'N/A' if value is None else f'{value:.1f} %'}</td>")
        else:
            cells.append(f"<td>{escape(_format_number(value))}</td>")
    return "".join(cells)


def _run_comparison_table(
    ammeter_type: str,
    runs: Sequence[Dict[str, Any]],
    metrics: Sequence[str],
) -> str:
    if len(runs) < 2:
        return ""
    rows = []
    for run in reversed(runs):
        result = run.get("ammeters", {}).get(ammeter_type)
        if result is None:
            continue
        summary = _summary(_measurement_records(result))
        marker = " (latest)" if run is runs[-1] else ""
        rows.append(
            f"<tr><th scope=\"row\">{escape(_run_label(run))}{marker}</th>"
            f"<td>{summary['attempts']}</td><td>{summary['passed']}</td>"
            f"<td>{summary['failed']}</td><td>{summary['simulated']}</td>"
            f"{_statistics_cells(summary, metrics)}</tr>"
        )
    return (
        "<h3>Run comparison (A)</h3>"
        '<div class="table-wrap"><table><thead><tr><th>Run</th>'
        "<th>Attempts</th><th>Passed</th><th>Failed</th><th>Simulated</th>"
        + _metric_headers(metrics)
        + "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>"
    )


def _failure_details(records: Sequence[Dict[str, Any]]) -> str:
    failures = [record for record in records if record["status"] == "failed"]
    if not failures:
        return ""
    labels = {"failed": "Real failure", "simulated": "Simulated"}
    rows = []
    for record in failures:
        error = record.get("error")
        reason = (
            str(error.get("message", "Measurement failed"))
            if isinstance(error, dict)
            else "Measurement failed"
        )
        rows.append(
            f"<tr><td>{record['cycle']}</td>"
            f"<td>{escape(labels[record['kind']])}"
            f"{escape(': ' + record['fault']) if record['fault'] else ''}</td>"
            f"<td>{escape(_format_number(record['value']))}</td>"
            f"<td>{escape(reason)}</td></tr>"
        )
    return (
        f"<details><summary>Failure details ({len(failures)})</summary>"
        '<div class="table-wrap"><table><thead><tr><th>Cycle</th>'
        "<th>Type</th><th>Value (A)</th><th>Reason</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div></details>"
    )


def _outcome_counts(run_result: Dict[str, Any]) -> Dict[str, int]:
    counts = {"passed": 0, "failed": 0, "simulated": 0}
    for result in run_result.get("ammeters", {}).values():
        for record in _measurement_records(result):
            counts[record["kind"]] += 1
    return counts


def _derived_note(run_result: Dict[str, Any]) -> str:
    derived = run_result.get("derived_from")
    if not isinstance(derived, dict):
        return ""
    changes = "; ".join(str(item) for item in derived.get("modifications", []))
    return (
        '<p class="simulation-note"><strong>Edited copy.</strong> This run was '
        "made from the archived run "
        f'<code translate=\"no\">{escape(str(derived.get("run_id", "?")))}</code> '
        f"by editing its data ({escape(changes)}). The values are not measured.</p>"
    )


def _log_note(run_result: Dict[str, Any]) -> str:
    name = run_result.get("log_file")
    if not name:
        return ""
    return (
        '&middot; <strong>Log:</strong> '
        f'<code translate="no">logs/{escape(str(name))}</code>'
    )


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


def _log_section(log_text: Optional[str]) -> str:
    """Run log without the per-reading DEBUG lines."""
    if not log_text:
        return ""
    lines = [
        line for line in log_text.splitlines() if LOG_HIDDEN_LEVEL not in line[:40]
    ]
    problems = sum(" WARNING " in line[:40] or " ERROR " in line[:40] for line in lines)
    return (
        "<section><h2>Run log</h2>"
        '<p class="muted">Key events of this run: tests, fault plan, every failed '
        "reading with its reason, and the result per device. Per-reading DEBUG "
        "lines stay in the log file.</p>"
        f"<details><summary>Show log ({len(lines)} lines, {problems} warnings "
        "or errors)</summary>"
        f'<pre class="log" translate="no">{escape(chr(10).join(lines))}</pre>'
        "</details></section>"
    )


def _tests_card(run_result: Dict[str, Any]) -> str:
    suite = run_result.get("test_suite")
    if not isinstance(suite, dict):
        return ""
    css = "pass-number" if suite.get("status") == "passed" else "fail-number"
    return (
        "<article><span>Unit tests passed</span>"
        f'<strong class="{css}">{suite.get("passed", 0)}/'
        f'{suite.get("total", 0)}</strong></article>'
    )


def _test_suite_section(run_result: Dict[str, Any]) -> str:
    suite = run_result.get("test_suite")
    if not isinstance(suite, dict):
        return (
            "<section><h2>Automated tests</h2>"
            '<p class="muted">The unit tests were not run for this report. '
            "<code translate=\"no\">python -m examples.run_tests</code> runs them and includes "
            "the results here.</p></section>"
        )
    rows = []
    for key, entry in suite.get("by_requirement", {}).items():
        state = "passed" if not entry["failed"] else "failed"
        rows.append(
            f"<tr><th scope=\"row\">{escape(key)}</th>"
            f"<td>{escape(str(entry['title']))}</td><td>{entry['total']}</td>"
            f"<td>{entry['passed']}</td><td>{entry['failed']}</td>"
            f'<td><span class="status {state}">{state.title()}</span></td></tr>'
        )
    test_rows = []
    for test in suite.get("tests", []):
        message = (
            f"<pre>{escape(str(test['message']))}</pre>"
            if test.get("status") == "failed" and test.get("message")
            else ""
        )
        status = escape(str(test.get("status", "unknown")))
        test_rows.append(
            f"<tr><td>{escape(str(test.get('requirement') or '-'))}</td>"
            f"<td>{escape(str(test.get('group', '')))}</td>"
            f"<td>{escape(str(test.get('description', '')))}{message}</td>"
            f'<td><span class="status {status}">{status.title()}</span></td>'
            f"<td>{test.get('duration_seconds', 0):.3f} s</td></tr>"
        )
    failed = suite.get("failed", 0)
    return (
        "<section><h2>Automated tests</h2>"
        f"<p><span class=\"status {escape(str(suite.get('status', 'unknown')))}\">"
        f"{escape(str(suite.get('status', 'unknown')).title())}</span> "
        f"{suite.get('passed', 0)} of {suite.get('total', 0)} tests passed, "
        f"{failed} failed, {suite.get('skipped', 0)} skipped, in "
        f"{suite.get('duration_seconds', 0):.2f} seconds. Tests that use the "
        "real emulators are in the group LiveEmulatorTests.</p>"
        '<div class="table-wrap"><table><thead><tr><th>Requirement</th>'
        "<th>What it covers</th><th>Tests</th><th>Passed</th><th>Failed</th>"
        "<th>Result</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
        f"<details{' open' if failed else ''}><summary>All tests "
        f"({suite.get('total', 0)})</summary>"
        '<div class="table-wrap"><table><thead><tr><th>Req.</th><th>Group</th>'
        "<th>Test</th><th>Result</th><th>Time</th></tr></thead><tbody>"
        + "".join(test_rows)
        + "</tbody></table></div></details></section>"
    )


def render_run_report(
    run_result: Dict[str, Any],
    comparison_runs: Optional[Sequence[Dict[str, Any]]] = None,
    log_text: Optional[str] = None,
) -> str:
    run_id = _run_id(run_result)
    comparison_by_id = {_run_id(run): run for run in comparison_runs or []}
    comparison_by_id.pop(run_id, None)
    other_runs = sorted(
        comparison_by_id.values(), key=lambda run: str(run.get("started_at", ""))
    )
    selected_runs = other_runs[-(MAX_COMPARISON_RUNS - 1) :] + [run_result]

    metrics = _report_metrics(run_result)
    charts = _charts_enabled(run_result)
    ammeters = run_result.get("ammeters", {})
    summary_rows = []
    detail_sections = []
    counts = _outcome_counts(run_result)
    device_counts = {"passed": 0, "failed": 0}

    for ammeter_type in AMMETER_ORDER:
        result = ammeters.get(ammeter_type)
        if result is None:
            summary_rows.append(
                f"<tr><th scope=\"row\">{escape(ammeter_type.title())}</th>"
                "<td>Not run</td>"
                + "<td>0</td>" * 4
                + "<td>N/A</td>" * len(metrics)
                + "</tr>"
            )
            continue

        raw_status = str(result.get("status", "unknown")).lower()
        status = escape(raw_status.title())
        if raw_status in device_counts:
            device_counts[raw_status] += 1
        sampling = result.get("sampling", {})
        records = _measurement_records(result)
        summary = _summary(records)
        summary_rows.append(
            f"<tr><th scope=\"row\">{escape(ammeter_type.title())}</th>"
            f"<td><span class=\"status {status.lower()}\">{status}</span></td>"
            f"<td>{summary['attempts']}</td><td>{summary['passed']}</td>"
            f"<td>{summary['failed']}</td><td>{summary['simulated']}</td>"
            f"{_statistics_cells(summary, metrics)}</tr>"
        )

        error = result.get("error")
        error_html = ""
        if isinstance(error, dict):
            message = escape(str(error.get("message", "Unknown error")))
            error_html = f'<p class="error"><strong>Problem:</strong> {message}</p>'
        sampling_details = (
            f"{summary['attempts']} attempts in "
            f"{_format_number(sampling.get('elapsed_seconds'))} seconds"
        )
        actual_frequency = sampling.get("actual_sampling_frequency_hz")
        if actual_frequency is not None:
            sampling_details += (
                f"; measured rate {_format_number(actual_frequency)} readings/second"
            )
        detail_sections.append(
            f'<section class="device" id="{escape(ammeter_type)}">'
            f"<h2>{escape(ammeter_type.title())}</h2>"
            f'<p><span class="status {status.lower()}">{status}</span> '
            f"{escape(sampling_details)}</p>"
            f"{error_html}"
            f"{_measurement_chart(ammeter_type, selected_runs) if charts else ''}"
            f"{_failure_details(records)}"
            f"{_run_comparison_table(ammeter_type, selected_runs, metrics)}"
            "</section>"
        )

    overall_error = ""
    error = run_result.get("error")
    if isinstance(error, dict):
        overall_error = (
            '<p class="error"><strong>Startup problem:</strong> '
            f"{escape(str(error.get('message', 'Unknown error')))}</p>"
        )

    summary_table = (
        '<div class="table-wrap"><table><thead><tr><th>Device</th>'
        "<th>Status</th><th>Attempts</th><th>Passed</th><th>Failed</th>"
        "<th>Simulated</th>"
        + _metric_headers(metrics, "A")
        + "</tr></thead><tbody>" + "".join(summary_rows) + "</tbody></table></div>"
    )
    cv_help = (
        '<p class="muted"><b>CV</b> (coefficient of variation) is the standard '
        "deviation as a percentage of the mean. It makes consistency comparable "
        "between ammeters whose currents differ by orders of magnitude: the "
        "lower, the more consistent. It describes spread, not accuracy.</p>"
        if "coefficient_of_variation_percent" in metrics
        else ""
    )
    overall = escape(str(run_result.get("status", "unknown")).lower())
    tests_card = _tests_card(run_result)
    tests_group = (
        "<div><h3>Automated tests</h3>"
        f'<div class="headline-counts">{tests_card}</div></div>'
        if tests_card
        else ""
    )
    graph_help = (
        f"""
          <section>
            <h2>How to read the graphs</h2>
            <ul>
              <li><span class="legend-pass">Green circles</span> passed the
                range check; <span class="legend-fail">red crosses</span>
                failed for a real reason; <span class="legend-sim">amber
                diamonds</span> failed because error simulation injected a
                fault on purpose (device switched off, no reply, bad reply,
                out-of-range value). The failure itself is real: the client
                and error handling ran on it.</li>
              <li>The dashed line is the mean of passed readings and the
                shaded band is one standard deviation around it: a narrow band
                means consistent readings.</li>
              <li>The blue line is a moving average of the last
                {TREND_WINDOW} passed readings (shorter for the first few
                points). It smooths noise; it does not forecast.</li>
              <li>With several runs selected, earlier runs appear as thin
                colored lines and the comparison table lists every run.</li>
            </ul>
            <p class="note">Readings come from randomized emulators, not from
              physical equipment, so they say nothing about physical
              accuracy.</p>
          </section>
        """
        if charts
        else ""
    )
    return _page(
        f"Ammeter run {run_id}",
        f"""
        <header>
          {_translation_widget(run_result)}
          <p class="eyebrow">Ammeter measurement report</p>
          <h1>Latest run</h1>
          <p><span class="status {overall}">{overall.title()}</span>
            <span class="muted">A device fails only on real problems:
            invalid replies, out-of-range values, connection errors.
            Simulated faults (caused on purpose by the automation) never fail a device.</span></p>
          <div class="count-groups">
            <div>
              <h3>Real device results</h3>
              <div class="headline-counts">
                <article><span>Readings passed</span>
                  <strong class="pass-number">{counts['passed']}</strong></article>
                <article><span>Real failures</span>
                  <strong class="fail-number">{counts['failed']}</strong></article>
                <article><span>Devices passed</span>
                  <strong class="pass-number">{device_counts['passed']}</strong></article>
                <article><span>Devices failed</span>
                  <strong class="fail-number">{device_counts['failed']}</strong></article>
              </div>
            </div>
            <div>
              <h3>Simulated by the automation</h3>
              <div class="headline-counts">
                <article><span>Simulated faults</span>
                  <strong class="sim-number">{counts['simulated']}</strong></article>
              </div>
            </div>
            {tests_group}
          </div>
          <p class="muted"><strong>Real</strong> readings are what the device
            did on its own. <strong>Simulated</strong> faults are cycles where
            the automation deliberately broke the emulator (switched it off,
            no reply, bad reply, out-of-range value) to test error handling.
            They are not device defects and are never counted against a
            device.</p>
          <p><strong>Run ID:</strong> <code translate="no">{escape(run_id)}</code>
            &middot; <strong>Started (UTC):</strong>
            {escape(_format_time(run_result.get('started_at')))}
            {_log_note(run_result)}</p>
          {_derived_note(run_result)}
          <p><strong>Sampling plan:</strong>
            {escape(_sampling_description(run_result))}
            &middot; <strong>Error simulation:</strong>
            {escape(_error_simulation_description(run_result))}
            &middot; <strong>Runs in graphs:</strong> {len(selected_runs)}</p>
          {overall_error}
        </header>
        <main>
          <section>
            <h2>Results per device</h2>
            <p class="muted">Statistics use passed readings only. Currents are
              in amperes (A). Each device has its own vertical scale.</p>
            {summary_table}
            {cv_help}
          </section>
          {graph_help}
          {''.join(detail_sections)}
          {_test_suite_section(run_result)}
          {_log_section(log_text)}
        </main>
        """,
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


def _page(title: str, body: str) -> str:
    plotly_library = get_plotlyjs() if go is not None else ""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; }}
    :root {{ color-scheme: dark; font-family: Inter, ui-sans-serif, system-ui, sans-serif; color: #f4f4f5; }}
    body {{ margin: 0; background: #090a0c; line-height: 1.55; }}
    header, main {{ max-width: 1180px; margin: auto; padding: 28px; }}
    header {{ background: #0e1013; border-bottom: 1px solid #292c31; }}
    main {{ display: grid; gap: 18px; }}
    section {{ min-width: 0; background: #141619; border: 1px solid #292c31; border-radius: 16px; padding: 22px; box-shadow: 0 12px 30px #0005; }}
    h1, h2, h3 {{ line-height: 1.2; letter-spacing: -.02em; }}
    h1 {{ font-size: clamp(2rem, 5vw, 3rem); margin: 8px 0 18px; }}
    h2 {{ font-size: 1.4rem; }}
    .eyebrow {{ color: #a1a1aa; font-size: .82rem; letter-spacing: .12em; text-transform: uppercase; }}
    .count-groups {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 8px 24px; }}
    .count-groups h3 {{ margin: 12px 0 0; font-size: .95rem; color: #a1a1aa; }}
    pre.log {{ color: #d4d4d8; max-height: 480px; overflow: auto; }}
    .headline-counts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin: 18px 0; }}
    .headline-counts article {{ display: grid; gap: 4px; padding: 14px 16px; border: 1px solid #30343a; border-radius: 12px; background: #171a1e; }}
    .headline-counts span {{ color: #a1a1aa; font-size: .86rem; }}
    .headline-counts strong {{ font-size: 1.8rem; }}
    .pass-number {{ color: #4ade80; }}
    .sim-number {{ color: #fbbf24; }}
    .legend-sim {{ color: #fbbf24; font-weight: 700; }}
    pre {{ white-space: pre-wrap; color: #fecaca; font-size: .8rem; }}
    .status.skipped {{ color: #d4d4d8; background: #27272a; border-color: #52525b; }}
    .muted {{ color: #a1a1aa; font-size: .92rem; }}
    .fail-number {{ color: #f87171; }}
    .table-wrap {{ width: 100%; max-width: 100%; overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border-bottom: 1px solid #30343a; padding: 11px 12px; text-align: left; white-space: nowrap; }}
    th {{ color: #d4d4d8; background: #1b1e22; font-size: .9rem; }}
    .status {{ display: inline-block; border: 1px solid transparent; border-radius: 999px; padding: 3px 11px; font-weight: 700; }}
    .status.passed {{ color: #86efac; background: #14532d55; border-color: #166534; }}
    .status.failed {{ color: #fca5a5; background: #7f1d1d55; border-color: #991b1b; }}
    .status.unknown {{ color: #d4d4d8; background: #27272a; border-color: #52525b; }}
    .chart-figure {{ margin: 12px 0 20px; }}
    .plotly-graph-div {{ width: 100%; max-width: 100%; }}
    figcaption {{ color: #a1a1aa; font-size: .92rem; margin-top: 8px; }}
    .legend-pass {{ color: #4ade80; font-weight: 700; }}
    .legend-fail {{ color: #f87171; font-weight: 700; }}
    .statistics-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }}
    .outcome-statistics {{ padding: 14px; border: 1px solid #30343a; border-radius: 12px; }}
    .outcome-statistics h3 {{ display: flex; justify-content: space-between; }}
    .outcome-statistics p, .empty {{ color: #a1a1aa; }}
    details {{ margin: 16px 0; border: 1px solid #4b262a; border-radius: 10px; padding: 12px; background: #211416; }}
    summary {{ color: #fca5a5; font-weight: 700; cursor: pointer; }}
    .note {{ border-left: 3px solid #a1a1aa; padding: 10px 14px; background: #1b1e22; color: #d4d4d8; }}
    .simulation-note {{ border-left: 3px solid #fbbf24; padding: 10px 14px; background: #292211; color: #fde68a; }}
    .error {{ color: #fecaca; background: #450a0a; padding: 12px 14px; border-radius: 10px; }}
    .empty {{ font-style: italic; }}
    .glossary {{ display: grid; grid-template-columns: minmax(150px, 1fr) 3fr; gap: 9px 16px; }}
    .glossary dt {{ font-weight: 700; color: #e4e4e7; }}
    .glossary dd {{ margin: 0; }}
    code {{ overflow-wrap: anywhere; color: #d4d4d8; }}
    @media (max-width: 720px) {{
      header, main {{ padding: 16px; }}
      section {{ padding: 16px; }}
      .headline-counts {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .statistics-grid {{ grid-template-columns: 1fr; }}
      .glossary {{ grid-template-columns: 1fr; }}
      .glossary dd {{ margin-bottom: 8px; }}
    }}
  </style>
  {('<script type="text/javascript">' + plotly_library + '</script>') if plotly_library else ''}
</head>
<body>
{body}
</body>
</html>
"""


def generate_report(
    run_result: Dict[str, Any],
    output_directory: Union[str, Path],
) -> Path:
    run_id = _run_id(run_result)
    comparison_limit = _comparison_limit(run_result)
    previous_runs = [
        run for run in list_runs(output_directory) if _run_id(run) != run_id
    ]
    previous_runs.sort(key=lambda run: str(run.get("started_at", "")))
    selected_previous = (
        previous_runs[-(comparison_limit - 1) :] if comparison_limit > 1 else []
    )
    comparison_runs = selected_previous + [run_result]

    html_directory = _html_directory(output_directory)
    html_directory.mkdir(parents=True, exist_ok=True)
    report_path = html_directory / "latest.html"
    report_path.write_text(
        render_run_report(
            run_result,
            comparison_runs,
            _read_log(output_directory, run_result),
        ),
        encoding="utf-8",
    )
    return report_path
