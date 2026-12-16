import math
from html import escape
from pathlib import Path
from typing import Any, Dict, List, Union
from uuid import UUID

from .result_store import PROJECT_ROOT, list_runs


AMMETER_ORDER = ("greenlee", "entes", "circutor")
STATISTIC_LABELS = {
    "mean": "Mean",
    "median": "Median",
    "standard_deviation": "Standard deviation",
    "minimum": "Minimum",
    "maximum": "Maximum",
}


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


def _measurement_chart(
    ammeter_type: str,
    measurements: List[float],
    mean: Any,
) -> str:
    if not measurements:
        return '<p class="empty">No readings were collected for this ammeter.</p>'
    if any(
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        for value in measurements
    ):
        raise ValueError(f"{ammeter_type} chart contains an invalid reading")

    width, height = 900, 340
    left, right, top, bottom = 82, 28, 26, 58
    plot_width = width - left - right
    plot_height = height - top - bottom
    low, high = min(measurements), max(measurements)
    spread = high - low
    padding = spread * 0.08 if spread else max(abs(low) * 0.08, 0.001)
    axis_low, axis_high = low - padding, high + padding

    def x_position(index: int) -> float:
        if len(measurements) == 1:
            return left + plot_width / 2
        return left + index * plot_width / (len(measurements) - 1)

    def y_position(value: float) -> float:
        return top + (axis_high - value) * plot_height / (axis_high - axis_low)

    points = " ".join(
        f"{x_position(index):.2f},{y_position(value):.2f}"
        for index, value in enumerate(measurements)
    )
    mean_line = ""
    if mean is not None:
        mean_y = y_position(float(mean))
        mean_line = (
            f'<line x1="{left}" y1="{mean_y:.2f}" x2="{left + plot_width}" '
            f'y2="{mean_y:.2f}" class="mean-line"/>'
            f'<text x="{left + plot_width - 4}" y="{mean_y - 6:.2f}" '
            'text-anchor="end" class="mean-label">Mean</text>'
        )

    escaped_name = escape(ammeter_type.title())
    return (
        '<figure class="chart-figure">'
        f'<svg class="chart" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{escaped_name} current readings by sample number">'
        f"<title>{escaped_name} current readings</title>"
        f'<line x1="{left}" y1="{top}" x2="{left}" '
        f'y2="{top + plot_height}" class="axis"/>'
        f'<line x1="{left}" y1="{top + plot_height}" '
        f'x2="{left + plot_width}" y2="{top + plot_height}" class="axis"/>'
        f'<polyline points="{points}" class="readings-line"/>'
        f'<text x="{left - 8}" y="{top + 5}" text-anchor="end" '
        f'class="axis-label">{_format_number(axis_high)}</text>'
        f'<text x="{left - 8}" y="{top + plot_height}" text-anchor="end" '
        f'class="axis-label">{_format_number(axis_low)}</text>'
        f'<text x="{left + plot_width / 2}" y="{height - 12}" '
        f'text-anchor="middle" class="axis-label">Sample number</text>'
        f'<text x="18" y="{top + plot_height / 2}" '
        f'transform="rotate(-90 18 {top + plot_height / 2})" '
        f'text-anchor="middle" class="axis-label">Current (A)</text>'
        f"{mean_line}</svg>"
        "<figcaption>Blue line: individual readings. Dashed line: mean. "
        "The vertical scale is specific to this ammeter.</figcaption></figure>"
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
    return "<table><tbody>" + "".join(rows) + "</tbody></table>"


def render_run_report(run_result: Dict[str, Any]) -> str:
    run_id = _run_id(run_result)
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

        readings = result.get("measurements", [])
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
        mean = statistics.get("mean") if isinstance(statistics, dict) else None
        chart = _measurement_chart(ammeter_type, readings, mean)
        detail_sections.append(
            f'<section class="device" id="{escape(ammeter_type)}">'
            f"<h2>{escape(ammeter_type.title())}</h2>"
            f'<p><strong>Status:</strong> <span class="status {status.lower()}">'
            f"{status}</span></p>"
            f"<p>{escape(sampling_details)}</p>"
            f"{error_html}"
            f"{chart}"
            f"{_statistics_table(statistics)}"
            "</section>"
        )

    error = run_result.get("error")
    overall_error = ""
    if error is not None:
        overall_error = (
            '<p class="error"><strong>Startup problem:</strong> '
            f"{escape(str(error.get('message', 'Unknown error')))}</p>"
        )

    summary_table = (
        "<table><thead><tr><th>Device</th><th>Status</th><th>Readings</th>"
        "<th>Mean</th><th>Standard deviation</th>"
        + "</tr></thead><tbody>"
        + "".join(summary_rows)
        + "</tbody></table>"
    )
    return _page(
        f"Ammeter run {run_id}",
        f"""
        <header>
          <p class="eyebrow">Ammeter measurement report</p>
          <h1>Run results</h1>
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
          {overall_error}
          <a href="history.html">View previous runs</a>
        </header>
        <main>
          <section>
            <h2>At a glance</h2>
            {summary_table}
          </section>
          <section>
            <h2>What do these numbers mean?</h2>
            <dl class="glossary">
              <dt>Mean</dt><dd>The average of all readings.</dd>
              <dt>Median</dt><dd>The middle reading after sorting the values.</dd>
              <dt>Standard deviation</dt>
              <dd>How spread out readings are. Lower means more consistent readings
                in this run; it does not prove greater accuracy.</dd>
              <dt>Minimum / Maximum</dt>
              <dd>The smallest and largest readings collected.</dd>
            </dl>
            <p class="note">These are simulated emulator readings, not measurements
              from physical equipment. Each graph uses its own vertical scale.</p>
          </section>
          {''.join(detail_sections)}
        </main>
        """,
    )


def render_history_report(runs: List[Dict[str, Any]]) -> str:
    rows = []
    for run in reversed(runs):
        run_id = _run_id(run)
        status = escape(str(run.get("status", "unknown")).title())
        cells = []
        for ammeter_type in AMMETER_ORDER:
            result = run.get("ammeters", {}).get(ammeter_type, {})
            statistics = result.get("statistics")
            mean = _format_number(
                statistics.get("mean") if isinstance(statistics, dict) else None
            )
            deviation = _format_number(
                statistics.get("standard_deviation")
                if isinstance(statistics, dict)
                else None
            )
            cells.append(f"<td>{mean} / {deviation} A</td>")
        rows.append(
            f'<tr><td><a href="{escape(run_id)}.html" title="{escape(run_id)}">'
            f"{escape(run_id[:8])}</a></td>"
            f"<td>{escape(str(run.get('started_at', 'N/A')))}</td>"
            f'<td><span class="status {status.lower()}">{status}</span></td>'
            f"{''.join(cells)}</tr>"
        )

    table = (
        "<table><thead><tr><th>Run ID</th><th>Started (UTC)</th><th>Status</th>"
        "<th>Greenlee mean / SD</th><th>ENTES mean / SD</th>"
        "<th>CIRCUTOR mean / SD</th></tr></thead><tbody>"
        + (
            "".join(rows)
            if rows
            else '<tr><td colspan="6">No archived runs yet.</td></tr>'
        )
        + "</tbody></table>"
    )
    return _page(
        "Ammeter run history",
        f"""
        <header>
          <p class="eyebrow">Ammeter measurement archive</p>
          <h1>Run history</h1>
          <p>Compare the mean and standard deviation from previous runs.
            These values describe simulated readings and do not rank accuracy.</p>
        </header>
        <main>{table}</main>
        """,
    )


def _page(title: str, body: str) -> str:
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
    table {{ width: 100%; border-collapse: collapse; display: block; overflow-x: auto; }}
    th, td {{ border-bottom: 1px solid #d5dde3; padding: 10px 12px; text-align: left; white-space: nowrap; }}
    th {{ background: #edf2f5; }}
    .status {{ display: inline-block; border-radius: 999px; padding: 2px 10px; font-weight: 700; }}
    .status.passed {{ color: #14532d; background: #dcfce7; }}
    .status.failed {{ color: #7f1d1d; background: #fee2e2; }}
    .status.unknown {{ color: #334155; background: #e2e8f0; }}
    .chart-figure {{ margin: 16px 0; }}
    .chart {{ display: block; width: 100%; max-height: 360px; }}
    figcaption {{ color: #475569; font-size: .95rem; }}
    .axis {{ stroke: #536575; stroke-width: 1.5; }}
    .axis-label {{ fill: #334155; font-size: 13px; }}
    .readings-line {{ fill: none; stroke: #1769aa; stroke-width: 2; vector-effect: non-scaling-stroke; }}
    .mean-line {{ stroke: #c2410c; stroke-width: 1.5; stroke-dasharray: 6 4; }}
    .mean-label {{ fill: #9a3412; font-size: 13px; }}
    .glossary {{ display: grid; grid-template-columns: minmax(150px, 1fr) 3fr; gap: 8px 16px; }}
    .glossary dt {{ font-weight: 700; }}
    .glossary dd {{ margin: 0; }}
    .note {{ border-left: 4px solid #1769aa; padding: 10px 14px; background: #eff6ff; }}
    .error {{ color: #7f1d1d; background: #fee2e2; padding: 10px; border-radius: 4px; }}
    .empty {{ color: #475569; font-style: italic; }}
    a {{ color: #075985; }}
    @media (max-width: 680px) {{
      header, main {{ padding: 14px; }}
      section {{ padding: 14px; }}
      .glossary {{ grid-template-columns: 1fr; }}
      .glossary dd {{ margin-bottom: 8px; }}
    }}
  </style>
</head>
<body>
{body}
</body>
</html>
"""


def generate_run_report(
    run_result: Dict[str, Any],
    output_directory: Union[str, Path],
) -> Path:
    html_directory = _html_directory(output_directory)
    html_directory.mkdir(parents=True, exist_ok=True)
    report_path = html_directory / f"{_run_id(run_result)}.html"
    report_path.write_text(render_run_report(run_result), encoding="utf-8")
    return report_path


def generate_history_report(output_directory: Union[str, Path]) -> Path:
    runs = list_runs(output_directory)
    html_directory = _html_directory(output_directory)
    html_directory.mkdir(parents=True, exist_ok=True)
    for run in runs:
        generate_run_report(run, output_directory)
    report_path = html_directory / "history.html"
    report_path.write_text(render_history_report(runs), encoding="utf-8")
    return report_path


def generate_reports(
    run_result: Dict[str, Any],
    output_directory: Union[str, Path],
) -> Dict[str, Path]:
    history_report = generate_history_report(output_directory)
    run_report = _html_directory(output_directory) / f"{_run_id(run_result)}.html"
    return {"run_report": run_report, "history_report": history_report}
