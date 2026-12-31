"""The CSV export."""
import tempfile
import unittest

import pandas as pd

from src.testing.analysis_export import save_csv
from support import _count_mode_config, _run_result


class AnalysisExportTests(unittest.TestCase):
    def test_csv_has_one_row_per_reading(self):
        run = _run_result(_count_mode_config())
        reading = {"cycle": 1, "value": None, "status": "failed",
                   "sample_time_seconds": 0.0, "error": {"type": "TimeoutError"}}
        run["config_tests"] = [
            {"device": "entes", "name": "count: fast", "readings": [reading]},
            {"device": None, "name": "refused"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            table = pd.read_csv(save_csv(run, directory))
        expected = 1 + sum(len(r["measurements"]) for r in run["ammeters"].values())
        self.assertEqual(len(table), expected)
        self.assertEqual(set(table["ammeter"]), set(run["ammeters"]))
        config_rows = table[table["test"] == "count: fast"]
        self.assertEqual(list(config_rows["error_type"]), ["TimeoutError"])
