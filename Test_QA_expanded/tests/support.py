"""Helpers shared by the test modules (not tests themselves)."""
import copy
import json
import re
import tempfile
import unittest
import yaml
from pathlib import Path
from unittest.mock import patch
from src.testing.scenario import ScenarioPlayer
from src.testing.test_framework import AmmeterTestFramework, calculate_statistics
from src.utils.config import load_config
from src.testing.html_report import render_run_report
from uuid import uuid4


def negative_test(method):
    """Mark a negative test: the input or the device is wrong on purpose, and the
    test passes only if the system refuses it or reports the failure. The report
    shows the mark as a tag next to the test.
    """
    method.negative = True
    return method


def _report_data(report):
    """The run data embedded in a report page (the page draws itself from it)."""
    match = re.search(
        r'<script type="application/json" id="report-data">(.*?)</script>', report, re.S
    )
    return json.loads(match.group(1))


def _legend_labels(figure):
    return [text.get_text() for text in figure.legends[0].get_texts()]


def _figures_of(run, comparison_runs=None):
    """The matplotlib figures the report draws, before they become PNG images."""
    figures = []

    def capture(figure):
        figures.append(figure)
        return "data:image/png;base64,"

    with patch("src.testing.charts.to_data_uri", capture):
        render_run_report(run, comparison_runs)
    return figures


def _device_result(config, ammeter_type):
    readings = {
        "greenlee": [0.2, 0.3, 0.4],
        "entes": [20.0, 30.0, 40.0],
        "circutor": [0.02, 0.03, 0.04],
    }[ammeter_type]
    reading_records = [
        {
            "cycle": index,
            "value": value,
            "status": "passed",
            "sample_time_seconds": (index - 1) * 0.5,
            "error": None,
        }
        for index, value in enumerate(readings, start=1)
    ]
    passed_statistics = calculate_statistics(readings)
    passed_statistics.update(
        {"count": len(readings), "numeric_count": len(readings)}
    )
    empty_statistics = {
        "count": 0,
        "numeric_count": 0,
        "mean": None,
        "median": None,
        "standard_deviation": None,
        "minimum": None,
        "maximum": None,
    }
    return {
        "ammeter_type": ammeter_type,
        "status": "passed",
        "sampling": {
            "mode": config["testing"]["sampling"]["mode"],
            "requested_count": 3,
            "total_duration_seconds": None,
            "sampling_frequency_hz": None,
            "collected_count": len(readings),
            "attempted_count": len(readings),
            "elapsed_seconds": 1.0,
            "actual_sampling_frequency_hz": 2.0,
        },
        "measurements": reading_records,
        "statistics": {
            "passed": passed_statistics,
            "failed": empty_statistics,
        },
        "error": None,
    }


def _count_mode_config():
    config = copy.deepcopy(load_config())
    sampling = config["testing"]["sampling"]
    sampling["mode"] = "count"
    sampling["measurements_count"] = 3
    sampling["total_duration_seconds"] = None
    sampling["sampling_frequency_hz"] = None
    return config


def _write_config(directory, config):
    config_path = Path(directory) / "config.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return config_path


def _run_result(config):
    return {
        "schema_version": 2,
        "run_id": str(uuid4()),
        "started_at": "2026-01-01T00:00:00Z",
        "finished_at": "2026-01-01T00:00:01Z",
        "status": "passed",
        "configuration": config,
        "ammeters": {
            name: _device_result(config, name)
            for name in ("greenlee", "entes", "circutor")
        },
        "error": None,
    }


def _scenario(**ammeters):
    return {"name": "test", "seed": 3, "ammeters": ammeters}


def _scripted_framework(scenario, count=20):
    config = _count_mode_config()
    config["testing"]["sampling"]["measurements_count"] = count
    directory = tempfile.TemporaryDirectory()
    framework = AmmeterTestFramework(
        _write_config(directory.name, config), scenario=ScenarioPlayer(scenario)
    )
    directory.cleanup()
    return framework


def _sample_suite():
    # Built here, not at module level, so discovery never runs it.
    class SampleChecks(unittest.TestCase):
        def test_passes(self):
            pass

        def test_fails(self):
            self.fail("deliberate failure for the report")

        @unittest.skip("not applicable")
        def test_skipped(self):
            pass

    return unittest.defaultTestLoader.loadTestsFromTestCase(SampleChecks)
