import math
import statistics
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union
from uuid import UUID

import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

from .result_store import PROJECT_ROOT, list_runs


AMMETER_ORDER = ("greenlee", "entes", "circutor")
STATISTIC_LABELS = {
    "mean": "Mean",
    "median": "Median",
    "standard_deviation": "Standard deviation",
    "minimum": "Minimum",
    "maximum": "Maximum",
}
MAX_COMPARISON_RUNS = 5
PROJECTION_CYCLES = 10
TREND_WINDOW = 5
OUTCOME_COLORS = {"passed": "#22c55e", "failed": "#ef4444"}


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
    failure_count = simulation.get("failures_per_ammeter", 0)
    if (
        isinstance(failure_count, bool)
        or not isinstance(failure_count, int)
    ):
        return "Enabled"
    return (
        f"Enabled · target {failure_count} per ammeter; "
        f"{_outcome_counts(run_result)['simulated']} injected in this run"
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
        raise ValueError(
            "history_runs_to_compare must be an integer in 1..5"
        )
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
            if (
                isinstance(cycle, bool)
                or not isinstance(cycle, int)
                or cycle < 1
                or status not in ("passed", "failed")
            ):
                raise ValueError("Ammeter measurement has invalid status or cycle")
        else:
            cycle = index
            value = measurement
            status = "passed"
            error = None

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
                "error": error,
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


def _moving_average_projection(
    records: Sequence[Dict[str, Any]],
) -> Optional[Dict[str, List[float]]]:
    passed = _passed_numeric_records(records)
    if not passed:
        return None

    trend_x = []
    trend_y = []
    window = []
    for record in passed:
        window.append(float(record["value"]))
        if len(window) > TREND_WINDOW:
            window.pop(0)
        trend_x.append(float(record["cycle"]))
        trend_y.append(statistics.mean(window))

    recent_values = [float(record["value"]) for record in passed[-TREND_WINDOW:]]
    baseline = statistics.mean(recent_values)
    projection_low = min(recent_values)
    projection_high = max(recent_values)
    last_cycle = max(float(record["cycle"]) for record in records)
    projection_x = [
        float(cycle)
        for cycle in range(
            int(last_cycle),
            int(last_cycle) + PROJECTION_CYCLES + 1,
        )
    ]
    projection_y = [baseline] * len(projection_x)
    return {
        "trend_x": trend_x,
        "trend_y": trend_y,
        "projection_x": projection_x,
        "projection_y": projection_y,
        "projection_low": [projection_low] * len(projection_x),
        "projection_high": [projection_high] * len(projection_x),
        "projection_sample_count": [float(len(recent_values))],
    }


def _measurement_chart(
    ammeter_type: str,
    runs: Sequence[Dict[str, Any]],
) -> str:
    figure = go.Figure()
    latest_records: List[Dict[str, Any]] = []
    for run_index, run in enumerate(runs):
        result = run.get("ammeters", {}).get(ammeter_type, {})
        records = _measurement_records(result)
        if run_index == len(runs) - 1:
            latest_records = records
        run_id = _run_id(run)
        started_at = str(run.get("started_at", "Unknown date")).replace("T", " ")
        run_label = escape(f"{started_at} | {run_id[:8]}")

        passed_records = _passed_numeric_records(records)
        if passed_records:
            figure.add_trace(
                go.Scatter(
                    x=[record["cycle"] for record in passed_records],
                    y=[record["value"] for record in passed_records],
                    mode="lines",
                    name=f"Reading sequence · {run_label}",
                    legendgroup=f"{run_id}-readings",
                    showlegend=False,
                    connectgaps=False,
                    line={"color": "#717780", "width": 1},
                    hoverinfo="skip",
                )
            )

        for outcome in ("passed", "failed"):
            points = [
                record
                for record in records
                if record["status"] == outcome and record["value"] is not None
            ]
            if not points:
                continue
            figure.add_trace(
                go.Scatter(
                    x=[record["cycle"] for record in points],
                    y=[record["value"] for record in points],
                    mode="markers",
                    name=f"{outcome.title()} · {run_label}",
                    legendgroup=f"{run_id}-{outcome}",
                    marker={
                        "color": OUTCOME_COLORS[outcome],
                        "size": 8,
                        "symbol": "circle" if outcome == "passed" else "x",
                    },
                    customdata=[
                        [
                            escape(outcome.title()),
                            escape(
                                str(
                                    record["error"].get("message", "")
                                    if isinstance(record.get("error"), dict)
                                    else ""
                                )
                            ),
                        ]
                        for record in points
                    ],
                    hovertemplate=(
                        "Cycle %{x}<br>Current %{y:.6f} A"
                        "<br>Outcome: %{customdata[0]}"
                        "<br>%{customdata[1]}"
                        "<extra>%{fullData.name}</extra>"
                    ),
                )
            )

    if not figure.data:
        return '<p class="empty">No numeric readings were collected for this ammeter.</p>'

    projection = _moving_average_projection(latest_records)
    if projection is not None:
        figure.add_trace(
            go.Scatter(
                x=projection["projection_x"],
                y=projection["projection_low"],
                mode="lines",
                line={"width": 0},
                showlegend=False,
                hoverinfo="skip",
            )
        )
        figure.add_trace(
            go.Scatter(
                x=projection["projection_x"],
                y=projection["projection_high"],
                mode="lines",
                line={"width": 0},
                fill="tonexty",
                fillcolor="rgba(251,191,36,0.12)",
                name=f"Recent {TREND_WINDOW}-reading range",
                hoverinfo="skip",
            )
        )
        figure.add_trace(
            go.Scatter(
                x=projection["trend_x"],
                y=projection["trend_y"],
                mode="lines",
                name=f"Moving average · last {TREND_WINDOW} passed",
                line={"color": "#f4f4f5", "width": 2.5},
                hovertemplate=(
                    "Moving average<br>Cycle %{x}<br>"
                    "Average: %{y:.6f} A<extra></extra>"
                ),
            )
        )
        figure.add_trace(
            go.Scatter(
                x=projection["projection_x"],
                y=projection["projection_y"],
                mode="lines+markers",
                name=f"Baseline projection · next {PROJECTION_CYCLES}",
                marker={"color": "#fbbf24", "size": 5},
                line={"color": "#fbbf24", "width": 2.5, "dash": "dash"},
                hovertemplate=(
                    "Projection baseline<br>Cycle %{x}<br>"
                    "Mean of last %{customdata:.0f} passed readings: "
                    "%{y:.6f} A<extra></extra>"
                ),
                customdata=[
                    projection["projection_sample_count"][0]
                ] * len(projection["projection_x"]),
            )
        )
        figure.add_vrect(
            x0=projection["projection_x"][0],
            x1=projection["projection_x"][-1],
            fillcolor="rgba(251,191,36,0.04)",
            line={"color": "#fbbf24", "width": 1, "dash": "dot"},
            layer="below",
            annotation_text="Projection zone",
            annotation_position="top left",
            annotation_font_color="#fbbf24",
        )

    figure.update_layout(
        title=f"{ammeter_type.title()} · passed and failed readings",
        template="plotly_dark",
        paper_bgcolor="#141619",
        plot_bgcolor="#141619",
        font={"color": "#f4f4f5"},
        height=430,
        hovermode="closest",
        xaxis_title="Measurement cycle",
        yaxis_title="Current (A)",
        xaxis={"gridcolor": "#35383d", "zerolinecolor": "#565a61"},
        yaxis={"gridcolor": "#35383d", "zerolinecolor": "#565a61"},
        legend_title_text="Outcome / run",
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.28,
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
    return (
        '<figure class="chart-figure">'
        f"{figure_html}"
        "<figcaption><span class=\"legend-pass\">Green circles: passed.</span> "
        "<span class=\"legend-fail\">Red crosses: failed.</span> A thin gray "
        "line connects passing readings only. Failed points stay visible but "
        "are excluded from the connector, moving average, and projection. The white "
        f"line is a {TREND_WINDOW}-reading moving average of passing values. "
        "The amber dashed baseline projects the average of the latest passing "
        f"values through the next {PROJECTION_CYCLES} cycles; the shaded area "
        "shows the range of those recent values. This is a visual reference, "
        "not a reliable prediction: emulator readings are randomized."
        "</figcaption></figure>"
    )


def _statistics_table(
    result: Dict[str, Any],
    records: Sequence[Dict[str, Any]],
) -> str:
    statistics = result.get("statistics")
    if not isinstance(statistics, dict):
        statistics = {}

    sections = []
    for outcome in ("passed", "failed"):
        outcome_records = [
            record for record in records if record["status"] == outcome
        ]
        outcome_statistics = statistics.get(outcome)
        if not isinstance(outcome_statistics, dict):
            outcome_statistics = (
                statistics if outcome == "passed" else {}
            )
        rows = []
        for key, label in STATISTIC_LABELS.items():
            value = _format_number(outcome_statistics.get(key))
            formatted = "N/A" if value == "N/A" else f"{value} A"
            rows.append(
                f"<tr><th scope=\"row\">{escape(label)}</th>"
                f"<td>{escape(formatted)}</td></tr>"
            )
        numeric_count = sum(
            record["value"] is not None for record in outcome_records
        )
        sections.append(
            '<div class="outcome-statistics">'
            f"<h3>{outcome.title()} readings "
            f"<span>{len(outcome_records)}</span></h3>"
            f"<p>{numeric_count} numeric value(s) available for statistics</p>"
            '<div class="table-wrap"><table><tbody>'
            + "".join(rows)
            + "</tbody></table></div></div>"
        )
    return '<div class="statistics-grid">' + "".join(sections) + "</div>"


def _failure_details(records: Sequence[Dict[str, Any]]) -> str:
    failures = [record for record in records if record["status"] == "failed"]
    if not failures:
        return ""
    rows = []
    for record in failures:
        value = _format_number(record["value"])
        error = record.get("error")
        reason = (
            str(error.get("message", "Measurement failed"))
            if isinstance(error, dict)
            else "Measurement failed"
        )
        rows.append(
            f"<tr><td>{record['cycle']}</td><td>{escape(value)}</td>"
            f"<td>{escape(reason)}</td></tr>"
        )
    return (
        f"<details><summary>Failure details ({len(failures)})</summary>"
        '<div class="table-wrap"><table><thead><tr><th>Cycle</th>'
        "<th>Value (A)</th><th>Reason</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div></details>"
    )


def _outcome_counts(run_result: Dict[str, Any]) -> Dict[str, int]:
    counts = {"passed": 0, "failed": 0, "simulated": 0}
    for result in run_result.get("ammeters", {}).values():
        for record in _measurement_records(result):
            counts[record["status"]] += 1
            error = record.get("error")
            if (
                isinstance(error, dict)
                and error.get("type") == "SimulatedMeasurementFailure"
            ):
                counts["simulated"] += 1
    return counts


def render_run_report(
    run_result: Dict[str, Any],
    comparison_runs: Optional[Sequence[Dict[str, Any]]] = None,
) -> str:
    run_id = _run_id(run_result)
    comparison_by_id = {
        _run_id(run): run for run in comparison_runs or []
    }
    comparison_by_id[run_id] = run_result
    other_runs = sorted(
        (
            run
            for other_id, run in comparison_by_id.items()
            if other_id != run_id
        ),
        key=lambda run: str(run.get("started_at", "")),
    )
    selected_runs = other_runs[-(MAX_COMPARISON_RUNS - 1) :] + [run_result]

    ammeters = run_result.get("ammeters", {})
    summary_rows = []
    detail_sections = []
    outcome_counts = _outcome_counts(run_result)
    device_counts = {"passed": 0, "failed": 0}

    for ammeter_type in AMMETER_ORDER:
        result = ammeters.get(ammeter_type)
        if result is None:
            summary_rows.append(
                f"<tr><th scope=\"row\">{escape(ammeter_type.title())}</th>"
                "<td>Not run</td><td>0</td><td>0</td><td>0</td>"
                "<td>N/A</td><td>N/A</td></tr>"
            )
            continue

        raw_status = str(result.get("status", "unknown")).lower()
        status = escape(raw_status.title())
        if raw_status in device_counts:
            device_counts[raw_status] += 1
        sampling = result.get("sampling", {})
        records = _measurement_records(result)
        passed_count = sum(
            record["status"] == "passed" for record in records
        )
        failed_count = sum(
            record["status"] == "failed" for record in records
        )
        statistics = result.get("statistics")
        passed_statistics = (
            statistics.get("passed")
            if isinstance(statistics, dict)
            and isinstance(statistics.get("passed"), dict)
            else statistics
        )
        mean = (
            _format_number(passed_statistics.get("mean"))
            if isinstance(passed_statistics, dict)
            else "N/A"
        )
        deviation = (
            _format_number(passed_statistics.get("standard_deviation"))
            if isinstance(passed_statistics, dict)
            else "N/A"
        )
        summary_rows.append(
            f"<tr><th scope=\"row\">{escape(ammeter_type.title())}</th>"
            f"<td><span class=\"status {status.lower()}\">{status}</span></td>"
            f"<td>{sampling.get('attempted_count', len(records))}</td>"
            f"<td>{passed_count}</td><td>{failed_count}</td>"
            f"<td>{mean} A</td><td>{deviation} A</td></tr>"
        )

        error = result.get("error")
        error_html = ""
        if isinstance(error, dict):
            message = escape(str(error.get("message", "Unknown error")))
            error_html = f'<p class="error"><strong>Problem:</strong> {message}</p>'
        sampling_details = (
            f"{sampling.get('attempted_count', len(records))} attempts; "
            f"{sampling.get('collected_count', 0)} numeric readings; "
            f"{passed_count} passed; {failed_count} failed; "
            f"{_format_number(sampling.get('elapsed_seconds'))} seconds"
        )
        simulated_count = sum(
            isinstance(record.get("error"), dict)
            and record["error"].get("type") == "SimulatedMeasurementFailure"
            for record in records
        )
        if simulated_count:
            sampling_details += f"; {simulated_count} simulated failures"
        actual_frequency = sampling.get("actual_sampling_frequency_hz")
        if sampling.get("mode") == "duration" and actual_frequency is not None:
            sampling_details += (
                f"; measured rate {_format_number(actual_frequency)} readings/second"
            )
        detail_sections.append(
            f'<section class="device" id="{escape(ammeter_type)}">'
            f"<h2>{escape(ammeter_type.title())}</h2>"
            f'<p><strong>Status:</strong> <span class="status {status.lower()}">'
            f"{status}</span></p>"
            f"<p>{escape(sampling_details)}</p>"
            f"{error_html}"
            f"{_measurement_chart(ammeter_type, selected_runs)}"
            f"{_failure_details(records)}"
            f"{_statistics_table(result, records)}"
            "</section>"
        )

    overall_error = ""
    error = run_result.get("error")
    if isinstance(error, dict):
        overall_error = (
            '<p class="error"><strong>Startup problem:</strong> '
            f"{escape(str(error.get('message', 'Unknown error')))}</p>"
        )

    passed_readings = outcome_counts["passed"]
    failed_readings = outcome_counts["failed"]
    summary_table = (
        '<div class="table-wrap"><table><thead><tr><th>Device</th>'
        "<th>Status</th><th>Attempts</th><th>Passed</th><th>Failed</th>"
        "<th>Passed mean</th><th>Passed standard deviation</th>"
        + "</tr></thead><tbody>"
        + "".join(summary_rows)
        + "</tbody></table></div>"
    )
    return _page(
        f"Ammeter run {run_id}",
        f"""
        <header>
          <p class="eyebrow">Ammeter measurement report</p>
          <h1>Latest run</h1>
          <p><strong>Overall status:</strong>
            <span class="status {escape(str(run_result.get('status', 'unknown')).lower())}">
              {escape(str(run_result.get('status', 'unknown')).title())}
            </span>
          </p>
          <div class="headline-counts">
            <article><span>Passed readings</span>
              <strong class="pass-number">{passed_readings}</strong></article>
            <article><span>Failed readings</span>
              <strong class="fail-number">{failed_readings}</strong></article>
            <article><span>Devices passed</span>
              <strong class="pass-number">{device_counts['passed']}</strong></article>
            <article><span>Devices failed</span>
              <strong class="fail-number">{device_counts['failed']}</strong></article>
          </div>
          <p><strong>Run ID:</strong> <code>{escape(run_id)}</code></p>
          <p><strong>Started (UTC):</strong>
            {escape(str(run_result.get('started_at', 'N/A')))}
          </p>
          <p><strong>Sampling plan:</strong>
            {escape(_sampling_description(run_result))}
          </p>
          <p class="simulation-note"><strong>Error simulation:</strong>
            {escape(_error_simulation_description(run_result))}
          </p>
          <p><strong>Runs shown in each graph:</strong> {len(selected_runs)}
            (latest run plus selected history)</p>
          {overall_error}
        </header>
        <main>
          <section>
            <h2>Device results</h2>
            {summary_table}
          </section>
          <section>
            <h2>How to read the graphs</h2>
            <p>Each graph is for one ammeter. Green circles passed the configured
              range check; red crosses failed. The legend identifies the run
              date and ID. You can compare 1 to 5 recent runs.</p>
            <p>The thin gray line connects measurements in cycle order. The
              white line smooths the last 5 passing readings (moving average).
              The amber dashed line is a baseline: the average of up to the
              last 5 passing readings, extended 10 cycles. Its shaded area is
              the range of those readings. This explains the calculation; it
              is not a reliable prediction because emulator readings are
              randomized.</p>
            <p class="note">These are randomized emulator readings, not
              measurements from physical equipment. A change in the line does
              not demonstrate physical measurement accuracy. When error
              simulation is enabled, some in-range readings are deliberately
              marked failed to demonstrate the failure-reporting workflow.</p>
          </section>
          <section>
            <h2>What do these numbers mean?</h2>
            <dl class="glossary">
              <dt>Passed / failed</dt>
              <dd>Each attempt is checked against the configured range. The
                runner continues through the sampling plan after a failure.</dd>
              <dt>Simulated failures</dt>
              <dd>The configured number is injected per ammeter when enough
                readings pass. Hover on a red cross to see its number within
                that injected set.</dd>
              <dt>Mean</dt><dd>The average for numeric readings in that outcome group.</dd>
              <dt>Median</dt><dd>The middle value after sorting that outcome group.</dd>
              <dt>Standard deviation</dt>
              <dd>How spread out numeric readings are. It is unavailable when
                there are fewer than two values; lower does not prove greater
                accuracy.</dd>
              <dt>Minimum / Maximum</dt>
              <dd>The smallest and largest numeric readings in that outcome group.</dd>
            </dl>
          </section>
          {''.join(detail_sections)}
        </main>
        """,
    )


def _page(title: str, body: str) -> str:
    plotly_library = get_plotlyjs()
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
    .headline-counts {{ display: grid; grid-template-columns: repeat(4, minmax(130px, 1fr)); gap: 12px; margin: 18px 0; }}
    .headline-counts article {{ display: grid; gap: 4px; padding: 14px 16px; border: 1px solid #30343a; border-radius: 12px; background: #171a1e; }}
    .headline-counts span {{ color: #a1a1aa; font-size: .86rem; }}
    .headline-counts strong {{ font-size: 1.8rem; }}
    .pass-number {{ color: #4ade80; }}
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
  <script type="text/javascript">{plotly_library}</script>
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
        render_run_report(run_result, comparison_runs),
        encoding="utf-8",
    )
    return report_path
