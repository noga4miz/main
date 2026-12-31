"""The report's graphs, drawn with matplotlib and seaborn as embedded PNG images."""
import base64
import io
from typing import Any, Dict, List, Optional, Sequence, Tuple

import matplotlib.style
import pandas as pd
import seaborn as sns
from matplotlib.figure import Figure


BACKGROUND = "#141619"
COLORS = {"passed": "#22c55e", "failed": "#ef4444"}
MARKERS = {"passed": "o", "failed": "X"}
EARLIER_RUN_COLORS = ("#60a5fa", "#c084fc", "#2dd4bf", "#f472b6")


def build_figure(
    title: str,
    records: Sequence[Dict[str, Any]],
    earlier_runs: Sequence[Tuple[str, Sequence[Dict[str, Any]]]],
    mean: Optional[float],
    deviation: Optional[float],
    average: Dict[str, List[float]],
    average_label: str,
) -> Optional[Figure]:
    """One ammeter's graph and the spread of its passed readings.

    `records` are the readings of the latest run; `earlier_runs` holds a label
    and the passed readings of each older run. None without numeric readings.
    """
    numeric = pd.DataFrame(
        [r for r in records if r["value"] is not None],
        columns=["cycle", "value", "kind"],
    )
    if numeric.empty:
        return None
    passed = numeric[numeric["kind"] == "passed"]

    # A Figure without pyplot needs no display and leaves no global state.
    figure = Figure(figsize=(11, 4.6), layout="constrained", facecolor=BACKGROUND)
    trend, spread = figure.subplots(1, 2, width_ratios=(4, 1))
    for axes in (trend, spread):
        axes.set_facecolor(BACKGROUND)
        axes.grid(color="#35383d")

    for index, (label, older) in enumerate(earlier_runs):
        if older:
            trend.plot(
                [r["cycle"] for r in older],
                [r["value"] for r in older],
                color=EARLIER_RUN_COLORS[index % len(EARLIER_RUN_COLORS)],
                linewidth=1,
                alpha=0.65,
                label=f"Earlier run {label}",
            )
    if deviation is not None:
        trend.axhspan(
            mean - deviation,
            mean + deviation,
            color="white",
            alpha=0.10,
            label="Mean ± 1 standard deviation (passed readings)",
        )
        trend.axhline(
            mean, color="#f4f4f5", linestyle="--", label="Mean (passed readings)"
        )
    if not passed.empty:
        trend.plot(passed["cycle"], passed["value"], color="#717780", linewidth=1)
    if len(passed) >= 2:
        trend.plot(
            average["x"], average["y"], color="#38bdf8", linewidth=2.5,
            label=average_label,
        )
    for kind, color in COLORS.items():
        points = numeric[numeric["kind"] == kind]
        if not points.empty:
            trend.scatter(
                points["cycle"], points["value"], color=color,
                marker=MARKERS[kind], zorder=3,
                label=f"{kind.title()} ({len(points)})",
            )
    trend.set(
        title=title,
        xlabel="Measurement cycle (1 = first attempt)",
        ylabel="Current (A)",
    )

    if not passed.empty:
        sns.boxplot(y=passed["value"], color="#38bdf8", ax=spread)
    spread.set(title="Spread (passed)", ylabel="")
    figure.legend(loc="outside lower center", ncols=3, frameon=False)
    return figure


def to_data_uri(figure: Figure) -> str:
    """The figure as a PNG that can be written straight into the HTML."""
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=100)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def render_png(*args: Any) -> Optional[str]:
    """`build_figure` in the report's dark style, as a data URI."""
    with matplotlib.style.context("dark_background"):
        figure = build_figure(*args)
        return None if figure is None else to_data_uri(figure)
