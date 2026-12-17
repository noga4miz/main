"""List archived runs, or rebuild the HTML report from one.

Examples (from the Test_QA_expanded directory):

  python -m examples.report_tool list
  python -m examples.report_tool render --run latest
"""
import argparse
from typing import Any, Dict, List, Optional, Sequence

from src.testing.html_report import generate_report
from src.testing.result_store import list_runs


def resolve_run(runs: Sequence[Dict[str, Any]], reference: str) -> Dict[str, Any]:
    if not runs:
        raise ValueError("No archived runs found")
    if reference == "latest":
        return runs[-1]
    matches = [run for run in runs if run["run_id"].startswith(reference)]
    if len(matches) != 1:
        raise ValueError(
            f"{len(matches)} runs match {reference!r}; use `list` to see run IDs"
        )
    return matches[0]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--results-dir", default="results")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show archived runs")
    render = commands.add_parser("render", help="rebuild the HTML report")
    render.add_argument("--run", default="latest", help="run ID, prefix or 'latest'")
    arguments = parser.parse_args(argv)

    try:
        runs = list_runs(arguments.results_dir)
        if arguments.command == "list":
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
