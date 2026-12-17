"""How the unit-test results themselves are reported."""
import json
import unittest
from src.testing import suite_runner
from src.testing.html_report import render_run_report
from support import _report_data, _count_mode_config, _run_result, _sample_suite


class TestSuiteReportingTests(unittest.TestCase):
    def test_suite_results_are_serializable_and_grouped(self):
        result = suite_runner.run_suite(suite=_sample_suite())
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(
            (result["total"], result["passed"], result["failed"], result["skipped"]),
            (3, 1, 1, 1),
        )
        failed = [t for t in result["tests"] if t["status"] == "failed"][0]
        self.assertIn("deliberate failure", failed["message"])
        self.assertEqual(result["by_requirement"]["other"]["total"], 3)

    def test_report_shows_automated_test_results(self):
        run = _run_result(_count_mode_config())
        without = _report_data(render_run_report(run))
        self.assertFalse(without["unit_tests"]["ran"])
        self.assertIn("The unit tests were not run", render_run_report(run))

        run["test_suite"] = suite_runner.run_suite(suite=_sample_suite())
        data = _report_data(render_run_report(run))
        self.assertTrue(data["unit_tests"]["ran"])
        statuses = sorted(t["status"] for t in data["unit_tests"]["tests"])
        self.assertEqual(statuses, ["failed", "passed", "skipped"])
        failed = [t for t in data["unit_tests"]["tests"] if t["status"] == "failed"][0]
        self.assertIn("deliberate failure for the report", failed["message"])
        self.assertEqual(data["unit_tests"]["status"], "failed")

    def test_looping_tests_report_one_result_per_ammeter(self):
        class Looping(unittest.TestCase):
            def test_each_ammeter(self):
                for name in ("greenlee", "entes", "circutor"):
                    with self.subTest(ammeter=name):
                        self.assertNotEqual(name, "entes")

        result = suite_runner.run_suite(
            suite=unittest.defaultTestLoader.loadTestsFromTestCase(Looping)
        )
        self.assertEqual(
            result["tests"][0]["devices"],
            {"greenlee": "passed", "entes": "failed", "circutor": "passed"},
        )
        self.assertEqual(result["tests"][0]["status"], "failed")

    def test_every_test_is_mapped_to_a_requirement(self):
        discovered = {
            suite_runner.method_name_of(test.id())
            for test in suite_runner._iter_tests(suite_runner.discover_tests())
            if not test.id().split(".")[-2].startswith("_")
        }
        self.assertEqual(discovered - set(suite_runner.TEST_REQUIREMENTS), set())
        self.assertTrue(
            set(suite_runner.TEST_REQUIREMENTS.values())
            <= set(suite_runner.REQUIREMENT_TITLES)
        )


if __name__ == "__main__":
    unittest.main()
