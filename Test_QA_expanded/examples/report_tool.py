"""List archived runs, rebuild the HTML report from one, or edit a copy.

Examples (from the Test_QA_expanded directory):

  python -m examples.report_tool list
  python -m examples.report_tool render --run latest
  python -m examples.report_tool mutate --from latest \\
      --fault greenlee:5:timeout --fault entes:10:out_of_range:injected \\
      --value circutor:3:0.5

`mutate` never changes the original archive: it saves a new run, marked as an
edited copy, and renders the report from it.
"""
import argparse
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from src.testing.faults import FAULT_KINDS
from src.testing.html_report import generate_report
from src.testing.result_store import list_runs, save_run
from src.testing.run_editor import mutate_run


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
    mutate = commands.add_parser("mutate", help="save an edited copy of a run")
    mutate.add_argument("--from", dest="source", default="latest")
    mutate.add_argument(
        "--fault",
        action="append",
        default=[],
        metavar="AMMETER:CYCLE:KIND[:injected]",
        help="kinds: " + ", ".join(FAULT_KINDS)
        + "; add ':injected' to show it as a deliberate (simulated) fault",
    )
    mutate.add_argument(
        "--value",
        action="append",
        default=[],
        metavar="AMMETER:CYCLE:AMPS",
        help="replace one reading (out-of-range values become failures)",
    )
    mutate.add_argument("--no-render", action="store_true")
    arguments = parser.parse_args(argv)

    try:
        runs = list_runs(arguments.results_dir)
        if arguments.command == "list":
            for run in runs:
                note = " (edited copy)" if run.get("derived_from") else ""
                print(
                    f"{run['run_id']}  {run.get('started_at', '?')}  "
                    f"{run.get('status', '?')}{note}"
                )
            return 0
        if arguments.command == "render":
            run = resolve_run(runs, arguments.run)
        else:
            source = resolve_run(runs, arguments.source)
            run = mutate_run(source, arguments.fault, arguments.value)
            print(f"JSON results: {save_run(run, arguments.results_dir)}")
        if arguments.command == "render" or not arguments.no_render:
            print(f"HTML report: {generate_report(run, arguments.results_dir)}")
        print(f"Run ID: {run['run_id']}  status: {run['status']}")
        return 0
    except (ValueError, KeyError, OSError) as exc:
        print(f"Error: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
