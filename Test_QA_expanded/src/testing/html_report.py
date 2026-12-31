"""Builds the HTML report page from a run.

The data shown on the page is prepared in `report_data`. To rebuild the report
of a saved run (from the Test_QA_expanded directory):

  python -m src.testing.html_report --list
  python -m src.testing.html_report --run latest
"""
import argparse
import json
from html import escape
from pathlib import Path
from string import Template
from typing import Any, Dict, List, Optional, Sequence, Union

from ..utils.config import PROJECT_ROOT
from .report_data import _is_scenario, _read_log, _run_id, build_report_data
from .result_store import list_runs


MAX_COMPARISON_RUNS = 5
ASSETS_DIRECTORY = Path(__file__).parent / "report_assets"


def _html_directory(output_directory: Union[str, Path]) -> Path:
    directory = Path(output_directory)
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    return directory / "html"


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


def _json_for_html(data: Any) -> str:
    return json.dumps(data, allow_nan=False).replace("<", "\\u003c")


def _asset(name: str) -> str:
    return (ASSETS_DIRECTORY / name).read_text(encoding="utf-8")


def render_run_report(
    run_result: Dict[str, Any],
    comparison_runs: Optional[Sequence[Dict[str, Any]]] = None,
    log_text: Optional[str] = None,
    json_href: Optional[str] = None,
    csv_href: Optional[str] = None,
) -> str:
    run_id = _run_id(run_result)
    comparison_by_id = {_run_id(run): run for run in comparison_runs or []}
    comparison_by_id.pop(run_id, None)
    other_runs = sorted(
        comparison_by_id.values(), key=lambda run: str(run.get("started_at", ""))
    )
    selected_runs = other_runs[-(MAX_COMPARISON_RUNS - 1) :] + [run_result]
    data = build_report_data(run_result, selected_runs, log_text, json_href, csv_href)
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


def _page(title: str, theme: str, body: str) -> str:
    return Template(_asset("page.html")).substitute(
        title=escape(title),
        theme=escape(theme),
        css=_asset("report.css"),
        js=_asset("report.js"),
        badge=(
            '<div class="scenario-badge" translate="no">Scenario run</div>'
            if theme == "scenario"
            else ""
        ),
        body=body,
    )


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
    csv_file = html_directory.parent / "csv" / f"{run_id}.csv"
    report_path.write_text(
        render_run_report(
            run_result,
            comparison_runs,
            _read_log(output_directory, run_result),
            json_href=f"../json/{json_file.name}" if json_file.is_file() else None,
            csv_href=f"../csv/{csv_file.name}" if csv_file.is_file() else None,
        ),
        encoding="utf-8",
    )
    return report_path


def resolve_run(runs: Sequence[Dict[str, Any]], reference: str) -> Dict[str, Any]:
    """The saved run named by `latest`, a run ID or a unique prefix of one."""
    if not runs:
        raise ValueError("No archived runs found")
    if reference == "latest":
        return runs[-1]
    matches = [run for run in runs if run["run_id"].startswith(reference)]
    if len(matches) != 1:
        raise ValueError(
            f"{len(matches)} runs match {reference!r}; use --list to see run IDs"
        )
    return matches[0]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild the HTML report from a saved run, or list the saved runs."
    )
    parser.add_argument("--results-dir", default="results")
    parser.add_argument("--list", action="store_true", help="show archived runs")
    parser.add_argument("--run", default="latest", help="run ID, prefix or 'latest'")
    arguments = parser.parse_args(argv)

    try:
        runs = list_runs(arguments.results_dir)
        if arguments.list:
            for run in runs:
                kind = " (scenario)" if run.get("scenario") else ""
                print(
                    f"{run['run_id']}  {run.get('started_at', '?')}  "
                    f"{run.get('status', '?')}{kind}"
                )
            return 0
        run = resolve_run(runs, arguments.run)
        print(f"HTML report: {generate_report(run, arguments.results_dir)}")
        print(f"Run ID: {run['run_id']}  status: {run['status']}")
        return 0
    except (ValueError, KeyError, OSError) as exc:
        print(f"Error: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
