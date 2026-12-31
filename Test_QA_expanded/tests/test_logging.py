"""Run logs and the log in the report."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from examples import run_tests
from pathlib import Path
from src.testing.html_report import generate_report
from src.testing.test_framework import AmmeterTestFramework
from src.utils.logger import TestLogger
from types import SimpleNamespace
from unittest.mock import patch
from support import (
    negative_test,
    _report_data,
    _device_result,
    _count_mode_config,
    _write_config,
    _run_result,
)


class LoggingTests(unittest.TestCase):
    def test_logger_writes_levels_to_a_file_per_run(self):
        with tempfile.TemporaryDirectory() as directory:
            logger = TestLogger("run-1", directory)
            other = TestLogger("run-2", directory)
            logger.debug("debug line")
            logger.info("info line")
            logger.warning("warning line")
            logger.error("error line")
            other.info("only in the other run")
            logger.close()
            other.close()
            text = logger.log_path.read_text(encoding="utf-8")
            self.assertEqual(logger.log_path.parent, Path(directory) / "logs")
            for level in ("DEBUG", "INFO", "WARNING", "ERROR"):
                self.assertIn(level, text)
            self.assertIn("warning line", text)
            self.assertNotIn("only in the other run", text)
            self.assertIn(
                "only in the other run", other.log_path.read_text(encoding="utf-8")
            )

    @negative_test
    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_framework_logs_failed_readings_with_their_reason(self, request_current):
        request_current.side_effect = [0.2, ConnectionError("device unavailable"), 0.4]
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(
                _write_config(directory, _count_mode_config())
            )
            logger = TestLogger("framework", directory)
            framework.logger = logger
            framework.run_test("greenlee")
            logger.close()
            text = logger.log_path.read_text(encoding="utf-8")
        self.assertIn("greenlee: sampling started", text)
        self.assertIn("greenlee cycle 2 failed: ConnectionError: device unavailable", text)
        self.assertRegex(text, r"WARNING .*cycle 2 failed")
        self.assertIn("greenlee: failed - 3 attempts, 2 passed, 1 failed", text)

    def test_report_shows_the_run_log_without_debug_lines(self):
        run = _run_result(_count_mode_config())
        run["log_file"] = "run.log"
        log_text = (
            "2026-01-01 00:00:00,000 INFO    greenlee: sampling started\n"
            "2026-01-01 00:00:00,001 DEBUG   greenlee cycle 1: 0.5 A passed\n"
            "2026-01-01 00:00:00,002 WARNING greenlee cycle 2 failed: <b>boom</b>\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "logs").mkdir()
            (Path(directory) / "logs" / "run.log").write_text(log_text, encoding="utf-8")
            report = generate_report(run, directory).read_text(encoding="utf-8")
        data = _report_data(report)
        self.assertEqual(len(data["log"]), 2)
        self.assertIn("greenlee: sampling started", data["log"][0])
        self.assertIn("cycle 2 failed: <b>boom</b>", data["log"][1])
        self.assertEqual(data["measurements"][0]["log"], data["log"])
        self.assertNotIn("<b>boom</b>", report)  # never raw markup in the page
        self.assertNotIn("cycle 1: 0.5 A passed", report)

    @negative_test
    def test_report_without_a_readable_log_has_no_log_section(self):
        run = _run_result(_count_mode_config())
        with tempfile.TemporaryDirectory() as directory:
            for name in (None, "missing.log", "../../etc/passwd"):
                run["log_file"] = name
                report = generate_report(run, directory).read_text(encoding="utf-8")
                self.assertEqual(_report_data(report)["log"], [])

    def test_runner_writes_a_log_and_records_its_name(self):
        config = _count_mode_config()
        with tempfile.TemporaryDirectory() as directory:
            config["result_management"]["output_directory"] = directory
            framework = SimpleNamespace(
                config=config,
                scenario=None,
                run_test=lambda name: _device_result(config, name),
            )
            with patch.object(
                run_tests, "AmmeterTestFramework", return_value=framework
            ), patch.object(run_tests, "start_emulator_fleet", return_value={}):
                with redirect_stdout(io.StringIO()):
                    result = run_tests.main()
            log_path = Path(directory) / "logs" / result["log_file"]
            text = log_path.read_text(encoding="utf-8")
        self.assertIn(f"Run {result['run_id']} started", text)
        self.assertIn(f"Run {result['run_id']} finished: passed", text)


if __name__ == "__main__":
    unittest.main()
