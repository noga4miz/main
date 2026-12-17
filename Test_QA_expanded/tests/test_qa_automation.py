import copy
import io
import json
import socket
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import yaml

from Ammeters.Greenlee_Ammeter import GreenleeAmmeter
from Ammeters.client import request_current_from_ammeter
import main as ammeter_main
from main import start_emulator_fleet, start_emulators
from examples import report_tool, run_tests
from src.testing.html_report import (
    _moving_average,
    _passed_numeric_records,
    generate_report,
    render_run_report,
)
from src.testing.result_store import list_runs, load_run, load_runs, save_run
from src.testing.run_editor import mutate_run
from src.testing import suite_runner
from src.testing.fault_injection import FaultController, build_fault_plan
from src.testing.test_framework import AmmeterTestFramework, calculate_statistics
from src.utils.config import load_config, validate_config
from src.utils.logger import TestLogger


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
    config["testing"]["error_simulation"]["enabled"] = False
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


class ConfigurationTests(unittest.TestCase):
    def test_default_configuration_contains_all_devices(self):
        config = load_config()
        self.assertEqual(set(config["ammeters"]), {"greenlee", "entes", "circutor"})

    def test_count_mode_rejects_duration_settings(self):
        config = copy.deepcopy(load_config())
        config["testing"]["sampling"]["total_duration_seconds"] = 10
        with self.assertRaisesRegex(ValueError, "Count mode"):
            validate_config(config)

    def test_measurement_count_must_be_an_integer(self):
        config = _count_mode_config()
        for invalid_count in (True, 50.0, 1):
            with self.subTest(invalid_count=invalid_count):
                config["testing"]["sampling"]["measurements_count"] = invalid_count
                with self.assertRaisesRegex(ValueError, "measurements_count"):
                    validate_config(config)

    def test_history_comparison_limit_is_capped_at_five(self):
        config = _count_mode_config()
        config["analysis"]["visualization"]["history_runs_to_compare"] = 6
        with self.assertRaisesRegex(ValueError, "in 1..5"):
            validate_config(config)

    def test_simulated_failure_count_must_be_non_negative_integer(self):
        config = _count_mode_config()
        for invalid_count in (-1, 3.0, True):
            with self.subTest(invalid_count=invalid_count):
                config["testing"]["error_simulation"][
                    "failures_per_ammeter"
                ] = invalid_count
                with self.assertRaisesRegex(ValueError, "failures_per_ammeter"):
                    validate_config(config)
        for valid_count in (0, 3):
            with self.subTest(valid_count=valid_count):
                config["testing"]["error_simulation"][
                    "failures_per_ammeter"
                ] = valid_count
                validate_config(config)

    def test_translation_widget_must_be_a_boolean(self):
        config = _count_mode_config()
        config["analysis"]["translation_widget"] = "yes"
        with self.assertRaisesRegex(ValueError, "translation_widget"):
            validate_config(config)

    def test_invalid_port_is_rejected(self):
        config = _count_mode_config()
        config["ammeters"]["greenlee"]["port"] = 0
        with self.assertRaisesRegex(ValueError, "port must be in"):
            validate_config(config)

    def test_emulator_command_must_match_device(self):
        config = _count_mode_config()
        config["ammeters"]["greenlee"]["command"] = "WRONG_COMMAND"
        with self.assertRaisesRegex(ValueError, "does not match its emulator"):
            start_emulators(config)


class MeasurementTests(unittest.TestCase):
    @patch("Ammeters.client.socket")
    def test_client_parses_numeric_responses_and_rejects_errors(
        self, socket_factory
    ):
        client_socket = socket_factory.return_value.__enter__.return_value
        client_socket.recv.return_value = b"12.5"
        self.assertEqual(
            request_current_from_ammeter(5001, b"MEASURE"),
            12.5,
        )
        client_socket.connect.assert_called_with(("localhost", 5001))
        client_socket.sendall.assert_called_with(b"MEASURE")

        client_socket.recv.return_value = b"ERROR: unsupported command"
        with self.assertRaisesRegex(ValueError, "invalid measurement"):
            request_current_from_ammeter(5001, b"WRONG")

        client_socket.recv.return_value = b""
        with self.assertRaisesRegex(ConnectionError, "returned no data"):
            request_current_from_ammeter(5001, b"MEASURE")

    def test_statistics_use_sample_standard_deviation(self):
        result = calculate_statistics([1.0, 2.0, 3.0])
        self.assertEqual(result["mean"], 2.0)
        self.assertEqual(result["median"], 2.0)
        self.assertEqual(result["standard_deviation"], 1.0)
        self.assertEqual(result["minimum"], 1.0)
        self.assertEqual(result["maximum"], 3.0)
        self.assertAlmostEqual(result["coefficient_of_variation_percent"], 50.0)
        self.assertIsNone(
            calculate_statistics([-1.0, 1.0])["coefficient_of_variation_percent"]
        )
        with self.assertRaisesRegex(ValueError, "At least two"):
            calculate_statistics([1.0])

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_run_reports_all_known_value_statistics(self, request_current):
        request_current.side_effect = [0.1, 0.2, 0.3, 0.4, 0.5]
        config = _count_mode_config()
        config["testing"]["sampling"]["measurements_count"] = 5
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        passed = framework.run_test("greenlee")["statistics"]["passed"]
        self.assertAlmostEqual(passed["mean"], 0.3)
        self.assertAlmostEqual(passed["median"], 0.3)
        self.assertAlmostEqual(passed["standard_deviation"], 0.158113883, places=8)
        self.assertEqual(passed["minimum"], 0.1)
        self.assertEqual(passed["maximum"], 0.5)
        self.assertAlmostEqual(
            passed["coefficient_of_variation_percent"], 0.158113883 / 0.3 * 100, places=5
        )
        self.assertEqual((passed["count"], passed["numeric_count"]), (5, 5))

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_count_run_collects_configured_samples(self, request_current):
        request_current.side_effect = [0.2, 0.3, 0.4]
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(
                _write_config(directory, _count_mode_config())
            )
        result = framework.run_test("greenlee")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(
            [reading["value"] for reading in result["measurements"]],
            [0.2, 0.3, 0.4],
        )
        self.assertEqual(result["sampling"]["collected_count"], 3)
        self.assertEqual(result["sampling"]["attempted_count"], 3)
        self.assertAlmostEqual(result["statistics"]["passed"]["mean"], 0.3)
        self.assertEqual(request_current.call_count, 3)

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_measurement_request_works_for_every_ammeter(self, request_current):
        config = _count_mode_config()
        valid_readings = {
            "greenlee": 0.5,
            "entes": 50.0,
            "circutor": 0.05,
        }
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))

        for name, value in valid_readings.items():
            with self.subTest(ammeter=name):
                request_current.reset_mock(return_value=True, side_effect=True)
                request_current.return_value = value
                result = framework.run_test(name)
                self.assertEqual(result["status"], "passed")
                self.assertEqual(result["sampling"]["attempted_count"], 3)
                self.assertEqual(result["statistics"]["passed"]["count"], 3)
                self.assertTrue(
                    all(
                        measurement["status"] == "passed"
                        for measurement in result["measurements"]
                    )
                )
                settings = config["ammeters"][name]
                self.assertEqual(
                    request_current.call_args_list[0].args,
                    (settings["port"], settings["command"].encode("utf-8")),
                )
                self.assertEqual(request_current.call_count, 3)

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_out_of_range_measurement_fails_explicitly(self, request_current):
        request_current.return_value = 1000.0
        result = AmmeterTestFramework().run_test("greenlee")
        self.assertEqual(result["status"], "failed")
        self.assertIn(
            "outside the configured range",
            result["measurements"][0]["error"]["message"],
        )
        # The default configuration stops after 5 failed requests in a row.
        self.assertEqual(result["sampling"]["attempted_count"], 5)
        self.assertEqual(result["statistics"]["failed"]["count"], 5)
        self.assertEqual(request_current.call_count, 5)
        self.assertEqual(result["error"]["type"], "DeviceUnresponsive")

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_failed_sample_does_not_stop_remaining_count_samples(
        self, request_current
    ):
        request_current.side_effect = [0.2, 1000.0, 0.4]
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(
                _write_config(directory, _count_mode_config())
            )
        result = framework.run_test("greenlee")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["sampling"]["attempted_count"], 3)
        self.assertEqual(result["statistics"]["passed"]["count"], 2)
        self.assertEqual(result["statistics"]["failed"]["count"], 1)
        self.assertEqual(result["statistics"]["failed"]["numeric_count"], 1)
        self.assertEqual(request_current.call_count, 3)

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_connection_errors_are_recorded_for_all_devices(self, request_current):
        config = _count_mode_config()
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))

        for name in config["ammeters"]:
            with self.subTest(ammeter=name):
                request_current.reset_mock()
                request_current.side_effect = ConnectionError("device unavailable")
                result = framework.run_test(name, measurements_count=3)
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["sampling"]["attempted_count"], 3)
                self.assertEqual(result["statistics"]["failed"]["count"], 3)
                self.assertEqual(result["statistics"]["failed"]["numeric_count"], 0)
                self.assertTrue(
                    all(item["value"] is None for item in result["measurements"])
                )
                self.assertEqual(
                    [item["error"]["type"] for item in result["measurements"]],
                    ["ConnectionError"] * 3,
                )
                self.assertEqual(request_current.call_count, 3)

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_configured_error_simulation_marks_selected_points_failed(
        self, request_current
    ):
        config = _count_mode_config()
        config["testing"]["error_simulation"] = {
            "enabled": True,
            "failures_per_ammeter": 2,
            "seed": 5,
            "fault_kinds": ["timeout"],
        }
        config["testing"]["sampling"]["measurements_count"] = 6

        class FakeController:
            """Stands in for the emulator: a pending fault makes the next
            request time out, as a stalled device would."""

            def __init__(self):
                self.pending = None
                self.events = []

            def apply(self, ammeter, kind):
                self.pending = kind
                self.events.append(("apply", ammeter, kind))

            def clear(self, ammeter):
                self.pending = None
                self.events.append(("clear", ammeter))

        controller = FakeController()

        def respond(port, command, timeout=None):
            if controller.pending == "timeout":
                raise TimeoutError("timed out")
            return 0.25

        request_current.side_effect = respond
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(
                _write_config(directory, config), fault_controller=controller
            )
        result = framework.run_test("greenlee")

        # Injected failures are real failures of the request, labelled as
        # deliberate; they do not fail the device.
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["statistics"]["passed"]["count"], 4)
        self.assertEqual(result["statistics"]["failed"]["count"], 2)
        injected = [m for m in result["measurements"] if m.get("injected_fault")]
        self.assertEqual(len(injected), 2)
        for reading in injected:
            self.assertEqual(reading["status"], "failed")
            self.assertEqual(reading["injected_fault"], "timeout")
            self.assertEqual(reading["error"]["type"], "TimeoutError")
        summary = result["error_simulation"]
        self.assertEqual(summary["injected_failure_count"], 2)
        self.assertEqual(summary["seed"], 5)
        self.assertEqual(
            summary["injected"],
            [{"cycle": m["cycle"], "fault": "timeout"} for m in injected],
        )
        self.assertEqual(
            [event[0] for event in controller.events], ["apply", "clear"] * 2
        )
        # The same seed produces the same plan.
        with tempfile.TemporaryDirectory() as directory:
            again = AmmeterTestFramework(
                _write_config(directory, config), fault_controller=FakeController()
            ).run_test("greenlee")
        self.assertEqual(
            summary["injected"], again["error_simulation"]["injected"]
        )

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_error_simulation_without_emulator_control_injects_nothing(
        self, request_current
    ):
        config = _count_mode_config()
        config["testing"]["error_simulation"] = {
            "enabled": True,
            "failures_per_ammeter": 2,
        }
        request_current.return_value = 0.25
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        result = framework.run_test("greenlee")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(result["error_simulation"]["injected_failure_count"], 0)
        self.assertFalse(result["error_simulation"]["active"])

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_unresponsive_device_stops_the_run_early(self, request_current):
        config = _count_mode_config()
        config["testing"]["sampling"]["measurements_count"] = 20
        config["testing"]["max_consecutive_failures"] = 3
        request_current.side_effect = [0.2, 0.3, TimeoutError("timed out")] + [
            TimeoutError("timed out")
        ] * 20
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        result = framework.run_test("greenlee")
        self.assertEqual(request_current.call_count, 5)
        self.assertEqual(result["sampling"]["attempted_count"], 5)
        self.assertTrue(result["sampling"]["stopped_early"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"]["type"], "DeviceUnresponsive")
        self.assertIn("3 consecutive", result["error"]["message"])

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_a_success_resets_the_failure_streak_and_limit_can_be_off(
        self, request_current
    ):
        config = _count_mode_config()
        config["testing"]["sampling"]["measurements_count"] = 6
        config["testing"]["max_consecutive_failures"] = 2
        request_current.side_effect = [0.2, TimeoutError("x"), 0.3, TimeoutError("x"), 0.4, 0.5]
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        result = framework.run_test("greenlee")
        self.assertEqual(result["sampling"]["attempted_count"], 6)
        self.assertFalse(result["sampling"]["stopped_early"])

        config["testing"]["max_consecutive_failures"] = None
        validate_config(config)
        request_current.side_effect = [TimeoutError("x")] * 6
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        self.assertEqual(framework.run_test("greenlee")["sampling"]["attempted_count"], 6)
        for invalid in (0, -1, 2.5, True, "3"):
            with self.subTest(invalid=invalid):
                config["testing"]["max_consecutive_failures"] = invalid
                with self.assertRaisesRegex(ValueError, "max_consecutive_failures"):
                    validate_config(config)

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_injected_faults_do_not_trip_the_failure_limit(self, request_current):
        config = _count_mode_config()
        config["testing"]["sampling"]["measurements_count"] = 8
        config["testing"]["max_consecutive_failures"] = 2
        config["testing"]["error_simulation"] = {
            "enabled": True,
            "failures_per_ammeter": 0,
            "scenarios": [
                {"ammeter": "greenlee", "from_cycle": 2, "to_cycle": 5, "fault": "timeout"}
            ],
        }

        class Controller:
            pending = False

            def apply(self, ammeter, kind):
                self.pending = True

            def clear(self, ammeter):
                self.pending = False

        controller = Controller()

        def respond(port, command, timeout=None):
            if controller.pending:
                raise TimeoutError("timed out")
            return 0.25

        request_current.side_effect = respond
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(
                _write_config(directory, config), fault_controller=controller
            )
        result = framework.run_test("greenlee")
        self.assertEqual(result["sampling"]["attempted_count"], 8)
        self.assertFalse(result["sampling"]["stopped_early"])
        self.assertEqual(result["status"], "passed")

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_duration_mode_collects_readings(self, request_current):
        config = _count_mode_config()
        sampling = config["testing"]["sampling"]
        sampling["mode"] = "duration"
        sampling["measurements_count"] = None
        sampling["total_duration_seconds"] = 0.05
        sampling["sampling_frequency_hz"] = 40
        request_current.return_value = 0.25
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        result = framework.run_test("greenlee")
        self.assertEqual(result["status"], "passed")
        self.assertGreaterEqual(result["sampling"]["collected_count"], 2)
        self.assertGreater(result["sampling"]["actual_sampling_frequency_hz"], 0)

    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_duration_sampling_uses_configured_schedule_and_duration(
        self, request_current
    ):
        config = _count_mode_config()
        sampling = config["testing"]["sampling"]
        sampling["mode"] = "duration"
        sampling["measurements_count"] = None
        sampling["total_duration_seconds"] = 1.0
        sampling["sampling_frequency_hz"] = 2.0
        request_current.return_value = 0.25
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))

        class FakeClock:
            now = 0.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds

        clock = FakeClock()
        fake_time = SimpleNamespace(
            monotonic=clock.monotonic,
            sleep=clock.sleep,
        )
        with patch("src.testing.test_framework.time", fake_time):
            result = framework.run_test("greenlee")

        self.assertEqual(result["sampling"]["collected_count"], 2)
        self.assertAlmostEqual(
            result["sampling"]["actual_sampling_frequency_hz"],
            2.0,
        )
        self.assertAlmostEqual(result["sampling"]["elapsed_seconds"], 1.0)


    @patch("src.testing.test_framework.request_current_from_ammeter")
    def test_count_mode_with_frequency_paces_the_configured_count(
        self, request_current
    ):
        config = _count_mode_config()
        sampling = config["testing"]["sampling"]
        sampling["measurements_count"] = 5
        sampling["sampling_frequency_hz"] = 2.0
        validate_config(config)
        request_current.return_value = 0.25
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))

        class FakeClock:
            now = 0.0

            def monotonic(self):
                return self.now

            def sleep(self, seconds):
                self.now += seconds

        clock = FakeClock()
        fake_time = SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep)
        with patch("src.testing.test_framework.time", fake_time):
            result = framework.run_test("greenlee")

        self.assertEqual(result["sampling"]["attempted_count"], 5)
        self.assertEqual(
            [round(m["sample_time_seconds"], 6) for m in result["measurements"]],
            [0.0, 0.5, 1.0, 1.5, 2.0],
        )
        self.assertAlmostEqual(
            result["sampling"]["actual_sampling_frequency_hz"], 2.0
        )

    def test_count_mode_rejects_non_positive_frequency(self):
        config = _count_mode_config()
        config["testing"]["sampling"]["sampling_frequency_hz"] = 0
        with self.assertRaisesRegex(ValueError, "sampling_frequency_hz"):
            validate_config(config)


def _free_port():
    with socket.socket() as probe:
        probe.bind(("localhost", 0))
        return probe.getsockname()[1]


class LiveEmulatorTests(unittest.TestCase):
    """Runs the real emulators on free ports; no mocked sockets."""

    @classmethod
    def setUpClass(cls):
        cls.config = _count_mode_config()
        cls.config["testing"]["sampling"]["measurements_count"] = 5
        for settings in cls.config["ammeters"].values():
            settings["port"] = _free_port()
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.config_path = _write_config(cls.directory.name, cls.config)
        with redirect_stdout(io.StringIO()):
            ammeter_main.main(cls.config_path)

    def test_main_returns_a_reading_for_every_ammeter(self):
        with patch.object(ammeter_main, "start_emulators") as already_running:
            already_running.return_value = {
                name: (settings["port"], settings["command"].encode("utf-8"))
                for name, settings in self.config["ammeters"].items()
            }
            with redirect_stdout(io.StringIO()):
                readings = ammeter_main.main(self.config_path)
        self.assertEqual(set(readings), {"greenlee", "entes", "circutor"})
        for name, value in readings.items():
            lower, upper = self.config["ammeters"][name]["current_range_a"]
            self.assertIsInstance(value, float)
            self.assertTrue(lower <= value <= upper, f"{name}: {value}")

    def test_framework_samples_every_live_ammeter(self):
        framework = AmmeterTestFramework(self.config_path)
        for name in self.config["ammeters"]:
            with self.subTest(ammeter=name):
                with redirect_stdout(io.StringIO()):
                    result = framework.run_test(name)
                self.assertEqual(result["status"], "passed")
                self.assertEqual(result["sampling"]["attempted_count"], 5)
                self.assertEqual(result["statistics"]["passed"]["count"], 5)

    def test_live_ammeter_rejects_wrong_command_explicitly(self):
        config = copy.deepcopy(self.config)
        config["ammeters"]["greenlee"]["command"] = "MEASURE_WRONG"
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        with redirect_stdout(io.StringIO()):
            result = framework.run_test("greenlee")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["statistics"]["failed"]["count"], 5)
        self.assertIn(
            "invalid measurement", result["measurements"][0]["error"]["message"]
        )

    def test_live_ammeter_unreachable_port_is_recorded(self):
        config = copy.deepcopy(self.config)
        config["ammeters"]["greenlee"]["port"] = _free_port()
        with tempfile.TemporaryDirectory() as directory:
            framework = AmmeterTestFramework(_write_config(directory, config))
        result = framework.run_test("greenlee")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["statistics"]["failed"]["numeric_count"], 0)
        self.assertEqual(
            result["measurements"][0]["error"]["type"], "ConnectionRefusedError"
        )


class EmulatorControlTests(unittest.TestCase):
    """The emulator can be turned off/on and made to misbehave on purpose."""

    def setUp(self):
        self.emulator = GreenleeAmmeter(_free_port())
        self.emulator.slow_seconds = 2.0
        self.addCleanup(self.emulator.stop)
        with redirect_stdout(io.StringIO()):
            self.emulator.start()
        self.command = self.emulator.get_current_command

    def _request(self):
        with redirect_stdout(io.StringIO()):
            return request_current_from_ammeter(
                self.emulator.port, self.command, timeout=0.3
            )

    def test_emulator_answers_normally_until_a_fault_is_set(self):
        self.assertGreater(self._request(), 0)
        self.emulator.set_fault("out_of_range", 150.0)
        self.assertEqual(self._request(), 150.0)
        self.emulator.clear_fault()
        self.assertLess(self._request(), 150.0)

    def test_each_server_fault_surfaces_as_its_own_client_error(self):
        expectations = {
            "empty_response": ConnectionError,
            "invalid_response": ValueError,
            "timeout": OSError,
        }
        for kind, error_type in expectations.items():
            with self.subTest(fault=kind):
                self.emulator.set_fault(kind)
                with self.assertRaises(error_type):
                    self._request()
        self.emulator.clear_fault()
        self.assertGreater(self._request(), 0)

    def test_emulator_can_be_turned_off_and_on_again(self):
        self.emulator.stop()
        self.assertFalse(self.emulator.is_running)
        with self.assertRaises(ConnectionRefusedError):
            self._request()
        self.emulator.stop()  # repeating is harmless
        with redirect_stdout(io.StringIO()):
            self.emulator.start()
        self.assertTrue(self.emulator.is_running)
        self.assertGreater(self._request(), 0)

    def test_emulator_rejects_unknown_fault_kinds(self):
        for arguments in (("nonsense",), ("out_of_range",)):
            with self.subTest(arguments=arguments):
                with self.assertRaises(ValueError):
                    self.emulator.set_fault(*arguments)


class FaultPlanTests(unittest.TestCase):
    def test_explicit_scenarios_fill_the_requested_cycles(self):
        simulation = {
            "failures_per_ammeter": 0,
            "scenarios": [
                {"ammeter": "entes", "from_cycle": 3, "to_cycle": 5, "fault": "connection_error"},
                {"ammeter": "entes", "at_cycle": 8, "fault": "timeout"},
                {"ammeter": "greenlee", "at_cycle": 1, "fault": "timeout"},
            ],
        }
        plan = build_fault_plan(simulation, "entes", 10, seed=1)
        self.assertEqual(
            plan,
            {3: "connection_error", 4: "connection_error", 5: "connection_error", 8: "timeout"},
        )
        self.assertEqual(build_fault_plan(simulation, "circutor", 10, seed=1), {})

    def test_random_plan_is_repeatable_and_leaves_cycles_untouched(self):
        simulation = {"failures_per_ammeter": 3, "fault_kinds": ["timeout", "empty_response"]}
        first = build_fault_plan(simulation, "greenlee", 20, seed=42)
        self.assertEqual(first, build_fault_plan(simulation, "greenlee", 20, seed=42))
        self.assertNotEqual(first, build_fault_plan(simulation, "greenlee", 20, seed=43))
        self.assertEqual(len(first), 3)
        self.assertTrue(set(first.values()) <= {"timeout", "empty_response"})
        self.assertTrue(all(1 <= cycle <= 20 for cycle in first))
        # Another ammeter gets its own plan from the same seed.
        self.assertNotEqual(first, build_fault_plan(simulation, "entes", 20, seed=42))

    def test_plan_always_leaves_two_cycles_without_faults(self):
        plan = build_fault_plan({"failures_per_ammeter": 50}, "greenlee", 5, seed=1)
        self.assertEqual(len(plan), 3)
        window = {"scenarios": [{"ammeter": "greenlee", "from_cycle": 1, "to_cycle": 99, "fault": "timeout"}]}
        self.assertEqual(sorted(build_fault_plan(window, "greenlee", 4, seed=1)), [1, 2, 3, 4])

    def test_configuration_validates_fault_settings(self):
        config = _count_mode_config()
        simulation = config["testing"]["error_simulation"]
        simulation.update(
            seed=7,
            fault_kinds=["timeout"],
            scenarios=[{"ammeter": "entes", "at_cycle": 2, "fault": "timeout"}],
        )
        config["testing"]["request_timeout_seconds"] = 0.5
        validate_config(config)
        invalid = [
            ("seed", "7"),
            ("seed", True),
            ("fault_kinds", []),
            ("fault_kinds", ["explode"]),
            ("scenarios", "all"),
            ("scenarios", [{"ammeter": "nobody", "at_cycle": 1, "fault": "timeout"}]),
            ("scenarios", [{"ammeter": "entes", "at_cycle": 1, "fault": "explode"}]),
            ("scenarios", [{"ammeter": "entes", "fault": "timeout"}]),
            ("scenarios", [{"ammeter": "entes", "at_cycle": 0, "fault": "timeout"}]),
            ("scenarios", [{"ammeter": "entes", "from_cycle": 5, "to_cycle": 2, "fault": "timeout"}]),
            ("scenarios", [{"ammeter": "entes", "at_cycle": 1, "from_cycle": 1, "to_cycle": 2, "fault": "timeout"}]),
        ]
        for key, value in invalid:
            with self.subTest(key=key, value=value):
                broken = copy.deepcopy(config)
                broken["testing"]["error_simulation"][key] = value
                with self.assertRaises(ValueError):
                    validate_config(broken)
        config["testing"]["request_timeout_seconds"] = 0
        with self.assertRaisesRegex(ValueError, "request_timeout_seconds"):
            validate_config(config)


class FaultInjectionLiveTests(unittest.TestCase):
    """Every fault kind, injected by controlling real emulators."""

    @classmethod
    def setUpClass(cls):
        cls.config = _count_mode_config()
        cls.config["testing"]["sampling"]["measurements_count"] = 9
        cls.config["testing"]["request_timeout_seconds"] = 0.3
        cls.config["testing"]["error_simulation"] = {
            "enabled": True,
            "failures_per_ammeter": 0,
            "scenarios": [
                {"ammeter": "greenlee", "at_cycle": 2, "fault": "connection_error"},
                {"ammeter": "greenlee", "at_cycle": 3, "fault": "timeout"},
                {"ammeter": "greenlee", "at_cycle": 4, "fault": "empty_response"},
                {"ammeter": "greenlee", "at_cycle": 5, "fault": "invalid_response"},
                {"ammeter": "greenlee", "from_cycle": 6, "to_cycle": 7, "fault": "out_of_range"},
            ],
        }
        for settings in cls.config["ammeters"].values():
            settings["port"] = _free_port()
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        config_path = _write_config(cls.directory.name, cls.config)
        with redirect_stdout(io.StringIO()):
            cls.fleet = start_emulator_fleet(cls.config)
        for emulator in cls.fleet.values():
            cls.addClassCleanup(emulator.stop)
        controller = FaultController(
            cls.fleet,
            0.3,
            {n: s["current_range_a"] for n, s in cls.config["ammeters"].items()},
        )
        cls.framework = AmmeterTestFramework(config_path, fault_controller=controller)
        with redirect_stdout(io.StringIO()):
            cls.greenlee = cls.framework.run_test("greenlee")
            cls.entes = cls.framework.run_test("entes")

    def test_each_fault_kind_produces_its_real_client_error(self):
        by_cycle = {m["cycle"]: m for m in self.greenlee["measurements"]}
        expected = {
            2: ("connection_error", "ConnectionRefusedError"),
            3: ("timeout", "TimeoutError"),
            4: ("empty_response", "ConnectionError"),
            5: ("invalid_response", "ValueError"),
            6: ("out_of_range", "ValueError"),
            7: ("out_of_range", "ValueError"),
        }
        for cycle, (fault, error_type) in expected.items():
            with self.subTest(cycle=cycle, fault=fault):
                reading = by_cycle[cycle]
                self.assertEqual(reading["status"], "failed")
                self.assertEqual(reading["injected_fault"], fault)
                self.assertEqual(reading["error"]["type"], error_type)
        self.assertIn("outside the configured range", by_cycle[6]["error"]["message"])
        self.assertIsNone(by_cycle[3]["value"])
        self.assertGreater(by_cycle[6]["value"], 100.0)

    def test_the_device_recovers_after_every_injected_fault(self):
        passed = [m["cycle"] for m in self.greenlee["measurements"] if m["status"] == "passed"]
        self.assertEqual(passed, [1, 8, 9])
        self.assertEqual(self.greenlee["error_simulation"]["injected_failure_count"], 6)
        self.assertTrue(all(e.is_running for e in self.fleet.values()))
        self.assertTrue(all(e.fault is None for e in self.fleet.values()))

    def test_injected_failures_do_not_fail_the_device_and_spare_the_others(self):
        self.assertEqual(self.greenlee["status"], "passed")
        self.assertEqual(self.greenlee["statistics"]["failed"]["count"], 6)
        self.assertEqual(self.entes["status"], "passed")
        self.assertEqual(self.entes["statistics"]["failed"]["count"], 0)
        self.assertEqual(self.entes["error_simulation"]["injected_failure_count"], 0)


class ResultAndReportTests(unittest.TestCase):
    def test_json_run_round_trip_and_duplicate_protection(self):
        config = _count_mode_config()
        run = _run_result(config)
        with tempfile.TemporaryDirectory() as directory:
            path = save_run(run, directory)
            self.assertEqual(load_run(run["run_id"], directory), run)
            self.assertEqual(list_runs(directory), [run])
            self.assertEqual(load_runs(directory, [run["run_id"]]), [run])
            self.assertEqual(load_runs(directory), [run])
            with self.assertRaises(FileExistsError):
                save_run(run, directory)
            self.assertTrue(path.is_file())

    def test_json_history_rejects_filename_run_id_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            json_directory = Path(directory) / "json"
            json_directory.mkdir()
            archived_run = {"run_id": str(uuid4())}
            mismatched_path = json_directory / f"{uuid4()}.json"
            mismatched_path.write_text(json.dumps(archived_run), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not match archive filename"):
                list_runs(directory)

    def test_html_report_explains_metrics_and_shows_all_graphs(self):
        config = _count_mode_config()
        run = _run_result(config)
        report = render_run_report(run)
        self.assertEqual(report.count('class="plotly-graph-div"'), 3)
        self.assertIn("How to read the graphs", report)
        self.assertIn("Measurement cycle", report)
        self.assertIn("Current (A)", report)
        self.assertIn("1 standard deviation (passed readings)", report)
        self.assertIn("Moving average of last 5 passed readings", report)
        self.assertNotIn("Baseline projection", report)
        self.assertIn("coefficient of variation", report)
        self.assertRegex(report, r"<td>\d+\.\d %</td>")
        for heading in ("Attempts", "Passed", "Failed", "Simulated", "Std dev", "CV"):
            self.assertIn(f"<th>{heading}", report)
        self.assertIn("Readings passed", report)
        self.assertIn("Real failures", report)
        self.assertIn("Simulated faults", report)

        run["ammeters"]["greenlee"]["sampling"]["mode"] = "duration"
        self.assertIn(
            "measured rate 2.000000 readings/second", render_run_report(run)
        )

    def test_html_report_separates_real_and_injected_failures(self):
        config = _count_mode_config()
        run = _run_result(config)
        greenlee = run["ammeters"]["greenlee"]
        greenlee["measurements"][1].update(
            status="failed",
            value=None,
            injected_fault="timeout",
            error={"type": "TimeoutError", "message": "timed out"},
        )
        greenlee["measurements"][2].update(
            status="failed",
            value=1000.0,
            error={"type": "ValueError", "message": "device unavailable"},
        )
        greenlee["error_simulation"] = {"enabled": True, "seed": 99}
        greenlee["status"] = "failed"
        run["status"] = "failed"
        run["configuration"]["testing"]["error_simulation"].update(
            {"enabled": True, "failures_per_ammeter": 1}
        )

        report = render_run_report(run)
        self.assertRegex(
            report,
            r"Readings passed</span>\s*<strong class=\"pass-number\">7</strong>",
        )
        self.assertRegex(
            report,
            r"Real failures</span>\s*<strong class=\"fail-number\">1</strong>",
        )
        self.assertRegex(
            report,
            r"Simulated faults</span>\s*<strong class=\"sim-number\">1</strong>",
        )
        self.assertIn("Simulated: timeout", report)
        self.assertIn("Real failure", report)
        self.assertIn("device unavailable", report)
        self.assertIn("1 simulated faults injected into the emulators in this run", report)
        self.assertIn("random target 1 per ammeter, seed 99", report)
        for color in ("#22c55e", "#ef4444"):
            self.assertIn(color, report)

    def test_report_tables_and_graphs_follow_the_configuration(self):
        run = _run_result(_count_mode_config())
        analysis = run["configuration"]["analysis"]
        analysis["statistical_metrics"] = [
            "mean", "median", "standard_deviation", "minimum", "maximum",
        ]
        analysis["visualization"]["enabled"] = False
        report = render_run_report(run)
        self.assertNotIn("<th>CV", report)
        self.assertNotIn("coefficient of variation", report)
        self.assertNotIn('class="plotly-graph-div"', report)
        self.assertNotIn("How to read the graphs", report)
        self.assertIn("Results per device", report)
        self.assertIn("Median (A)", report)

        analysis["visualization"]["enabled"] = True
        analysis["statistical_metrics"] = list(analysis["statistical_metrics"]) + [
            "coefficient_of_variation_percent"
        ]
        with_everything = render_run_report(run)
        self.assertEqual(with_everything.count('class="plotly-graph-div"'), 3)
        self.assertIn("<th>CV</th>", with_everything)

    def test_configuration_rejects_unknown_statistics(self):
        config = _count_mode_config()
        config["analysis"]["statistical_metrics"] = list(
            config["analysis"]["statistical_metrics"]
        ) + ["kurtosis"]
        with self.assertRaisesRegex(ValueError, "unknown metric"):
            validate_config(config)

    def test_report_shows_dates_as_plain_utc_time(self):
        run = _run_result(_count_mode_config())
        run["started_at"] = "2026-12-17T09:16:51.956123Z"
        report = render_run_report(run)
        self.assertIn("2026-12-17 09:16:51", report)
        self.assertNotIn("09:16:51.956", report)

    def test_translation_widget_is_off_by_default_and_charts_stay_untranslated(self):
        run = _run_result(_count_mode_config())
        report = render_run_report(run)
        self.assertNotIn("translate.google.com", report)
        self.assertIn('<html lang="en">', report)
        self.assertIn('class="chart-figure" translate="no"', report)

    def test_translation_widget_is_added_when_enabled(self):
        run = _run_result(_count_mode_config())
        run["configuration"]["analysis"]["translation_widget"] = True
        report = render_run_report(run)
        self.assertEqual(report.count("translate.google.com/translate_a/element.js"), 1)
        self.assertIn('id="google_translate_element"', report)

    def test_html_report_works_without_plotly(self):
        report_module = __import__(
            "src.testing.html_report", fromlist=["go"]
        )
        run = _run_result(_count_mode_config())
        with patch.object(report_module, "go", None):
            report = render_run_report(run)
        self.assertNotIn('class="plotly-graph-div"', report)
        self.assertIn("Plotly is not installed", report)
        self.assertIn("Results per device", report)
        self.assertIn("0.300000", report)

    def test_run_comparison_table_lists_each_run(self):
        config = _count_mode_config()
        first = _run_result(config)
        first["started_at"] = "2026-01-01T00:00:00Z"
        second = _run_result(config)
        second["started_at"] = "2026-01-02T00:00:00Z"
        second["ammeters"]["greenlee"]["measurements"][0]["value"] = 0.9
        report = render_run_report(second, [first, second])
        self.assertEqual(report.count("<h3>Run comparison (A)</h3>"), 3)
        self.assertIn("2026-01-01 00:00:00 | " + first["run_id"][:8], report)
        self.assertIn("(latest)", report)
        self.assertIn("Earlier run 2026-01-01 00:00:00", report)
        single = render_run_report(second)
        self.assertNotIn("Run comparison", single)

    def test_html_report_rejects_invalid_run_id(self):
        with self.assertRaisesRegex(ValueError, "valid run ID"):
            render_run_report({"run_id": "../history"})

    def test_moving_average_uses_only_passed_values(self):
        records = [
            {"cycle": 1, "value": 10.0, "status": "passed"},
            {"cycle": 2, "value": 20.0, "status": "passed"},
            {"cycle": 3, "value": 1000.0, "status": "failed"},
            {"cycle": 4, "value": 40.0, "status": "passed"},
            {"cycle": 5, "value": 50.0, "status": "passed"},
            {"cycle": 6, "value": 60.0, "status": "passed"},
            {"cycle": 7, "value": 70.0, "status": "passed"},
        ]
        self.assertEqual(
            [record["cycle"] for record in _passed_numeric_records(records)],
            [1, 2, 4, 5, 6, 7],
        )
        average = _moving_average(records)
        self.assertEqual(average["x"], [1.0, 2.0, 4.0, 5.0, 6.0, 7.0])
        self.assertEqual(
            average["y"], [10.0, 15.0, 70 / 3, 30.0, 36.0, 48.0]
        )

    def test_report_overlays_run_measurements_with_dates(self):
        config = _count_mode_config()
        first_run = _run_result(config)
        first_run["started_at"] = "2026-01-01T00:00:00Z"
        second_run = _run_result(config)
        second_run["started_at"] = "2026-01-02T00:00:00Z"
        later_readings = {
            "greenlee": [0.3, 0.4, 0.5],
            "entes": [30.0, 40.0, 50.0],
            "circutor": [0.03, 0.04, 0.05],
        }
        for ammeter_type, readings in later_readings.items():
            result = second_run["ammeters"][ammeter_type]
            result["measurements"] = readings
            result["statistics"] = calculate_statistics(readings)

        report = render_run_report(second_run, [first_run, second_run])
        self.assertEqual(report.count('class="plotly-graph-div"'), 3)
        self.assertIn("2026-01-01 00:00:00", report)
        self.assertIn("2026-01-02 00:00:00", report)
        self.assertIn(first_run["run_id"][:8], report)
        self.assertIn(second_run["run_id"][:8], report)

    def test_report_uses_only_the_configured_number_of_recent_runs(self):
        config = _count_mode_config()
        config["analysis"]["visualization"]["history_runs_to_compare"] = 2
        runs = []
        for day in range(1, 4):
            run = _run_result(config)
            run["started_at"] = f"2026-01-0{day}T00:00:00Z"
            runs.append(run)

        with tempfile.TemporaryDirectory() as directory:
            for run in runs:
                save_run(run, directory)
            report_path = generate_report(runs[-1], directory)
            report = report_path.read_text(encoding="utf-8")
            self.assertEqual(report.count('class="plotly-graph-div"'), 3)
            self.assertNotIn("2026-01-01T00:00:00Z", report)
            self.assertIn("2026-01-02 00:00:00", report)
            self.assertIn("2026-01-03 00:00:00", report)

    def test_runner_archives_json_and_generates_html(self):
        config = _count_mode_config()
        with tempfile.TemporaryDirectory() as directory:
            config["result_management"]["output_directory"] = directory
            framework = SimpleNamespace(
                config=config,
                run_test=lambda name: _device_result(config, name),
            )
            with patch.object(
                run_tests, "AmmeterTestFramework", return_value=framework
            ):
                with patch.object(
                    run_tests, "start_emulator_fleet", return_value={}
                ) as start_emulators:
                    with redirect_stdout(io.StringIO()):
                        results = [run_tests.main(), run_tests.main()]

            self.assertEqual(start_emulators.call_count, 2)
            self.assertEqual(
                [result["status"] for result in results],
                ["passed", "passed"],
            )
            run_ids = [result["run_id"] for result in results]
            self.assertNotEqual(run_ids[0], run_ids[1])
            self.assertEqual(len(list_runs(directory)), 2)
            for run_id in run_ids:
                json_path = Path(directory) / "json" / f"{run_id}.json"
                self.assertTrue(json_path.is_file())
            report_path = Path(directory) / "html" / "latest.html"
            self.assertTrue(report_path.is_file())
            self.assertIn(run_ids[-1], report_path.read_text(encoding="utf-8"))
            self.assertEqual(
                list((Path(directory) / "html").glob("*.html")),
                [report_path],
            )


class RunEditorTests(unittest.TestCase):
    def setUp(self):
        self.run = _run_result(_count_mode_config())

    def test_run_editor_creates_labelled_copy_and_keeps_original(self):
        original = json.loads(json.dumps(self.run))
        edited = mutate_run(self.run, faults=["greenlee:1:timeout"])
        self.assertEqual(self.run, original)
        self.assertNotEqual(edited["run_id"], self.run["run_id"])
        self.assertEqual(edited["derived_from"]["run_id"], self.run["run_id"])
        self.assertEqual(
            edited["derived_from"]["modifications"], ["fault greenlee:1:timeout"]
        )

    def test_run_editor_applies_every_fault_kind_and_recomputes(self):
        expected_types = {
            "timeout": "TimeoutError",
            "connection_error": "ConnectionRefusedError",
            "empty_response": "ConnectionError",
            "invalid_response": "ValueError",
            "out_of_range": "ValueError",
        }
        for kind, error_type in expected_types.items():
            with self.subTest(kind=kind):
                edited = mutate_run(self.run, faults=[f"entes:2:{kind}"])
                result = edited["ammeters"]["entes"]
                reading = result["measurements"][1]
                self.assertEqual(reading["status"], "failed")
                self.assertEqual(reading["error"]["type"], error_type)
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["statistics"]["passed"]["count"], 2)
                self.assertEqual(result["statistics"]["failed"]["count"], 1)
                self.assertEqual(edited["status"], "failed")
                self.assertEqual(
                    edited["ammeters"]["greenlee"]["status"], "passed"
                )
        timeout = mutate_run(self.run, faults=["entes:2:timeout"])
        self.assertIsNone(timeout["ammeters"]["entes"]["measurements"][1]["value"])
        outlier = mutate_run(self.run, faults=["entes:2:out_of_range"])
        self.assertGreater(
            outlier["ammeters"]["entes"]["measurements"][1]["value"], 200.0
        )

    def test_run_editor_injected_failure_does_not_fail_the_device(self):
        edited = mutate_run(self.run, faults=["greenlee:1:timeout:injected"])
        result = edited["ammeters"]["greenlee"]
        self.assertEqual(result["measurements"][0]["injected_fault"], "timeout")
        self.assertEqual(result["status"], "passed")
        self.assertEqual(edited["status"], "passed")
        self.assertEqual(result["error_simulation"]["injected_failure_count"], 1)
        self.assertEqual(
            result["error_simulation"]["injected"],
            [{"cycle": 1, "fault": "timeout"}],
        )
        real = mutate_run(edited, faults=["greenlee:1:timeout"])
        self.assertNotIn("injected_fault", real["ammeters"]["greenlee"]["measurements"][0])
        self.assertEqual(real["ammeters"]["greenlee"]["status"], "failed")

    def test_run_editor_value_changes_follow_the_range_rule(self):
        edited = mutate_run(self.run, values=["greenlee:1:0.9", "entes:3:999"])
        greenlee = edited["ammeters"]["greenlee"]
        self.assertEqual(greenlee["measurements"][0]["value"], 0.9)
        self.assertEqual(greenlee["status"], "passed")
        self.assertAlmostEqual(
            greenlee["statistics"]["passed"]["mean"], (0.9 + 0.3 + 0.4) / 3
        )
        entes = edited["ammeters"]["entes"]
        self.assertEqual(entes["measurements"][2]["status"], "failed")
        self.assertIn("outside the configured range",
                      entes["measurements"][2]["error"]["message"])

    def test_run_editor_rejects_invalid_requests(self):
        for kwargs in (
            {},
            {"faults": ["greenlee:1:oops"]},
            {"faults": ["greenlee:99:timeout"]},
            {"faults": ["nobody:1:timeout"]},
            {"faults": ["greenlee:timeout"]},
            {"faults": ["greenlee:1:timeout:real"]},
            {"values": ["greenlee:1:0.5:injected"]},
            {"values": ["greenlee:1:abc"]},
            {"values": ["greenlee:1:nan"]},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    mutate_run(self.run, **kwargs)

    def test_report_tool_edits_a_copy_and_rebuilds_the_report(self):
        with tempfile.TemporaryDirectory() as directory:
            save_run(self.run, directory)
            with redirect_stdout(io.StringIO()) as output:
                code = report_tool.main(
                    [
                        "--results-dir", directory, "mutate",
                        "--fault", "greenlee:2:timeout",
                        "--value", "circutor:1:0.05",
                    ]
                )
            self.assertEqual(code, 0)
            runs = list_runs(directory)
            self.assertEqual(len(runs), 2)
            self.assertEqual(load_run(self.run["run_id"], directory), self.run)
            report = (Path(directory) / "html" / "latest.html").read_text(
                encoding="utf-8"
            )
            self.assertIn("Edited copy.", report)
            self.assertIn("fault greenlee:2:timeout", report)
            self.assertIn("timed out", report)

            (Path(directory) / "html" / "latest.html").unlink()
            with redirect_stdout(io.StringIO()):
                self.assertEqual(
                    report_tool.main(["--results-dir", directory, "render"]), 0
                )
                self.assertEqual(
                    report_tool.main(["--results-dir", directory, "list"]), 0
                )
                self.assertEqual(
                    report_tool.main(
                        ["--results-dir", directory, "render", "--run", "zzz"]
                    ),
                    2,
                )
            self.assertTrue((Path(directory) / "html" / "latest.html").is_file())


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
        self.assertIn("<h2>Run log</h2>", report)
        self.assertIn("greenlee: sampling started", report)
        self.assertIn("cycle 2 failed: &lt;b&gt;boom&lt;/b&gt;", report)
        self.assertNotIn("cycle 1: 0.5 A passed", report)
        self.assertIn("1 warnings or errors", report)

    def test_report_without_a_readable_log_has_no_log_section(self):
        run = _run_result(_count_mode_config())
        with tempfile.TemporaryDirectory() as directory:
            for name in (None, "missing.log", "../../etc/passwd"):
                run["log_file"] = name
                report = generate_report(run, directory).read_text(encoding="utf-8")
                self.assertNotIn("<h2>Run log</h2>", report)

    def test_runner_writes_a_log_and_records_its_name(self):
        config = _count_mode_config()
        with tempfile.TemporaryDirectory() as directory:
            config["result_management"]["output_directory"] = directory
            framework = SimpleNamespace(
                config=config,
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


class TestSuiteReportingTests(unittest.TestCase):
    def _sample_suite(self):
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

    def test_suite_results_are_serializable_and_grouped(self):
        result = suite_runner.run_suite(suite=self._sample_suite())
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
        without = render_run_report(run)
        self.assertIn("The unit tests were not run", without)

        run["test_suite"] = suite_runner.run_suite(suite=self._sample_suite())
        report = render_run_report(run)
        self.assertIn("<h2>Automated tests</h2>", report)
        self.assertIn("1 of 3 tests passed, 1 failed, 1 skipped", report)
        self.assertIn("deliberate failure for the report", report)
        self.assertIn("Unit tests passed", report)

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
