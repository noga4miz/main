"""The CSV export."""
import tempfile
import unittest

import pandas as pd

from src.testing.analysis_export import save_csv
from support import _count_mode_config, _run_result


class AnalysisExportTests(unittest.TestCase):
    def test_csv_has_one_row_per_reading(self):
        run = _run_result(_count_mode_config())
        with tempfile.TemporaryDirectory() as directory:
            table = pd.read_csv(save_csv(run, directory))
        expected = sum(len(r["measurements"]) for r in run["ammeters"].values())
        self.assertEqual(len(table), expected)
        self.assertEqual(set(table["ammeter"]), set(run["ammeters"]))
