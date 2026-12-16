import math
from html import escape
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Union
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
RUN_COLORS = ("#1769aa", "#c2410c", "#059669", "#7c3aed", "#0891b2")
MAX_COMPARISON_RUNS = 5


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
        return f"{sampling.get('measurements_count', 'N/A')} readings per ammeter"
    if sampling.get("mode") == "duration":
        return (
            f"{sampling.get('total_duration_seconds', 'N/A')} seconds at "
            f"{sampling.get('sampling_frequency_hz', 'N/A')} Hz"
        )
    return "Sampling configuration unavailable"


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


def _measurement_chart(
    ammeter_type: str,
    runs: Sequence[Dict[str, Any]],
) -> str:
    figure = go.Figure()
    for run in runs:
        result = run.get("ammeters", {}).get(ammeter_type, {})
        measurements = result.get("measurements", [])
        if not isinstance(measurements, list):
            raise ValueError(f"{ammeter_type} chart readings must be a list")
        if not measurements:
            continue
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in measurements
        ):
            raise ValueError(f"{ammeter_type} chart contains an invalid reading")

        run_id = _run_id(run)
        started_at = str(run.get("started_at", "Unknown date")).replace("T", " ")
        status = str(run.get("status", "unknown")).title()
        figure.add_trace(
            go.Scatter(
                x=list(range(1, len(measurements) + 1)),
                y=measurements,
                mode="lines+markers",
                name=f"{started_at} | {run_id[:8]} ({status})",
                hovertemplate=(
                    "Cycle %{x}<br>Current %{y:.6f} A"
                    "<extra>%{fullData.name}</extra>"
                ),
            )
        )

    if not figure.data:
        return '<p class="empty">No readings were collected for this ammeter.</p>'

    figure.update_layout(
        title=f"{ammeter_type.title()} readings by run",
        template="plotly_white",
        colorway=list(RUN_COLORS),
        height=420,
        hovermode="x",
        xaxis_title="Measurement cycle",
        yaxis_title="Current (A)",
        legend_title_text="Run start time (UTC)",
        legend={
            "orientation": "h",
            "yanchor": "top",
            "y": -0.3,
            "xanchor": "left",
            "x": 0,
        },
        margin={"l": 70, "r": 24, "t": 58, "b": 120},
    )
    figure_html = figure.to_html(
        full_html=False,
        include_plotlyjs=False,
        config={"responsive": True, "displaylogo": False},
    )
    return (
        '<figure class="chart-figure">'
        f"{figure_html}"
        "<figcaption>Each color represents one run; the legend shows its date "
        "and run ID. Values are randomized by the emulator, so lines can "
        "fluctuate rather than follow a steady trend.</figcaption></figure>"
    )


def _statistics_table(statistics: Any) -> str:
    if not isinstance(statistics, dict):
        return '<p class="empty">Statistics are unavailable.</p>'

    rows = []
    for key, label in STATISTIC_LABELS.items():
        value = _format_number(statistics.get(key))
        rows.append(
            f"<tr><th scope=\"row\">{escape(label)}</th>"
            f"<td>{escape(value)} A</td></tr>"
        )
    return (
        '<div class="table-wrap"><table><tbody>'
        + "".join(rows)
        + "</tbody></table></div>"
    )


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

    for ammeter_type in AMMETER_ORDER:
        result = ammeters.get(ammeter_type)
        if result is None:
            summary_rows.append(
                f"<tr><th scope=\"row\">{escape(ammeter_type.title())}</th>"
                "<td>Not run</td><td>0</td>"
                "<td>N/A</td><td>N/A</td>"
                + "</tr>"
            )
            continue

        status = escape(str(result.get("status", "unknown")).title())
        sampling = result.get("sampling", {})
        statistics = result.get("statistics")
        mean = (
            _format_number(statistics.get("mean"))
            if isinstance(statistics, dict)
            else "N/A"
        )
        deviation = (
            _format_number(statistics.get("standard_deviation"))
            if isinstance(statistics, dict)
            else "N/A"
        )
        summary_rows.append(
            f"<tr><th scope=\"row\">{escape(ammeter_type.title())}</th>"
            f"<td><span class=\"status {status.lower()}\">{status}</span></td>"
            f"<td>{escape(str(sampling.get('collected_count', 0)))}</td>"
            f"<td>{mean} A</td><td>{deviation} A</td></tr>"
        )

        error = result.get("error")
        error_html = ""
        if error is not None:
            message = escape(str(error.get("message", "Unknown error")))
            error_html = f'<p class="error"><strong>Problem:</strong> {message}</p>'
        sampling_details = (
            f"{sampling.get('collected_count', 0)} readings collected; "
            f"{_format_number(sampling.get('elapsed_seconds'))} seconds"
        )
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
            f"{_statistics_table(statistics)}"
            "</section>"
        )

    overall_error = ""
    error = run_result.get("error")
    if error is not None:
        overall_error = (
            '<p class="error"><strong>Startup problem:</strong> '
            f"{escape(str(error.get('message', 'Unknown error')))}</p>"
        )

    summary_table = (
        '<div class="table-wrap"><table><thead><tr><th>Device</th>'
        "<th>Status</th><th>Readings</th>"
        "<th>Mean</th><th>Standard deviation</th>"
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
          <p><strong>Run ID:</strong> <code>{escape(run_id)}</code></p>
          <p><strong>Started (UTC):</strong>
            {escape(str(run_result.get('started_at', 'N/A')))}
          </p>
          <p><strong>Sampling plan:</strong>
            {escape(_sampling_description(run_result))}
          </p>
          <p><strong>Runs shown in each graph:</strong> {len(selected_runs)}
            (latest run plus selected history)</p>
          {overall_error}
        </header>
        <main>
          <section>
            <h2>At a glance</h2>
            {summary_table}
          </section>
          <section>
            <h2>How to read the graphs</h2>
            <p>Each of the three graphs is for one ammeter. The x-axis is the
              measurement cycle, and each colored line is a separate run. Use
              the legend dates to distinguish old and new results. The number
              of runs shown is configurable from 1 to 5.</p>
            <p class="note">These are randomized emulator readings, not
              measurements from physical equipment. A change in the line does
              not demonstrate physical measurement accuracy.</p>
          </section>
          <section>
            <h2>What do these numbers mean?</h2>
            <dl class="glossary">
              <dt>Mean</dt><dd>The average of all readings in this run.</dd>
              <dt>Median</dt><dd>The middle reading after sorting the values.</dd>
              <dt>Standard deviation</dt>
              <dd>How spread out readings are. Lower means more consistent
                readings in this run; it does not prove greater accuracy.</dd>
              <dt>Minimum / Maximum</dt>
              <dd>The smallest and largest readings collected.</dd>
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
    :root {{ color-scheme: light; font-family: Arial, sans-serif; color: #17212b; }}
    body {{ margin: 0; background: #f3f6f8; line-height: 1.5; }}
    header, main {{ max-width: 1120px; margin: auto; padding: 24px; }}
    header {{ background: #fff; border-bottom: 1px solid #d5dde3; }}
    main {{ display: grid; gap: 20px; }}
    section {{ background: #fff; border: 1px solid #d5dde3; border-radius: 8px; padding: 20px; }}
    h1, h2 {{ line-height: 1.2; }}
    .eyebrow {{ color: #475f73; font-size: .9rem; text-transform: uppercase; }}
    .table-wrap {{ width: 100%; max-width: 100%; overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border-bottom: 1px solid #d5dde3; padding: 10px 12px; text-align: left; white-space: nowrap; }}
    th {{ background: #edf2f5; }}
    .status {{ display: inline-block; border-radius: 999px; padding: 2px 10px; font-weight: 700; }}
    .status.passed {{ color: #14532d; background: #dcfce7; }}
    .status.failed {{ color: #7f1d1d; background: #fee2e2; }}
    .status.unknown {{ color: #334155; background: #e2e8f0; }}
    .chart-figure {{ margin: 16px 0; }}
    .plotly-graph-div {{ width: 100%; }}
    figcaption {{ color: #475569; font-size: .95rem; }}
    .note {{ border-left: 4px solid #1769aa; padding: 10px 14px; background: #eff6ff; }}
    .error {{ color: #7f1d1d; background: #fee2e2; padding: 10px; border-radius: 4px; }}
    .empty {{ color: #475569; font-style: italic; }}
    .glossary {{ display: grid; grid-template-columns: minmax(150px, 1fr) 3fr; gap: 8px 16px; }}
    .glossary dt {{ font-weight: 700; }}
    .glossary dd {{ margin: 0; }}
    a {{ color: #075985; }}
    @media (max-width: 680px) {{
      header, main {{ padding: 14px; }}
      section {{ padding: 14px; }}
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
