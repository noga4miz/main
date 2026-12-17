import copy
import io
import json
import re
import socket
import tempfile
import threading
import time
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
from main import start_emulators
from examples import report_tool, run_tests
from src.testing.html_report import (
    _moving_average,
    _passed_numeric_records,
    generate_report,
    render_run_report,
)
from src.testing.result_store import list_runs, load_run, load_runs, save_run
from src.testing import suite_runner
from src.testing.scenario import (
    ScenarioPlayer,
    build_fault_plan,
    check_expectations,
    load_scenario,
    validate_scenario,
)
from src.testing.test_framework import AmmeterTestFramework, calculate_statistics
from src.utils.config import load_config, validate_config
from src.utils.logger import TestLogger



def _report_data(report):
    """The run data embedded in a report page (the page draws itself from it)."""
    match = re.search(
        r'<script type="application/json" id="report-data">(.*?)</script>', report, re.S
    )
    return json.loads(match.group(1))


def _trace_names(measurement):
    return [trace.get("name", "") for trace in measurement["figure"]["data"]]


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
        # The emulator closes the connection on a command it does not know.
        self.assertIn(
            "returned no data", result["measurements"][0]["error"]["message"]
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


class MisbehavingGreenlee(GreenleeAmmeter):
    """Test-only emulator: answers each connection as scripted.

    Subclassing keeps the supplied emulator untouched. Script entries: "ok",
    "empty" (close without reply), "invalid" (not a number), a number as text
    (sent as the reading), or "slow" (stays silent for a while).
    """

    def __init__(self, port, script):
        super().__init__(port)
        self.script = list(script)

    def start_server(self, ready_event=None):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("localhost", self.port))
            server.listen()
            if ready_event is not None:
                ready_event.set()
            while True:
                conn, _ = server.accept()
                with conn:
                    conn.recv(1024)
                    step = self.script.pop(0) if self.script else "ok"
                    if step == "ok":
                        conn.sendall(str(self.measure_current()).encode())
                    elif step == "invalid":
                        conn.sendall(b"ERROR: device fault")
                    elif step == "slow":
                        time.sleep(1.0)
                    elif step != "empty":
                        conn.sendall(step.encode())


class ServerFaultTests(unittest.TestCase):
    """The real client and framework against a server that misbehaves."""

    SCRIPT = ["ok", "empty", "invalid", "150", "ok", "slow"]

    @classmethod
    def setUpClass(cls):
        cls.config = _count_mode_config()
        cls.config["testing"]["sampling"]["measurements_count"] = len(cls.SCRIPT)
        cls.config["testing"]["request_timeout_seconds"] = 0.3
        cls.config["testing"]["max_consecutive_failures"] = None
        port = _free_port()
        cls.config["ammeters"]["greenlee"]["port"] = port
        emulator = MisbehavingGreenlee(port, cls.SCRIPT)
        ready = threading.Event()
        threading.Thread(
            target=emulator.start_server, kwargs={"ready_event": ready}, daemon=True
        ).start()
        assert ready.wait(5)
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        with redirect_stdout(io.StringIO()):
            cls.result = AmmeterTestFramework(
                _write_config(cls.directory.name, cls.config)
            ).run_test("greenlee")

    def test_each_server_misbehaviour_surfaces_as_its_own_error(self):
        by_cycle = {m["cycle"]: m for m in self.result["measurements"]}
        expected = {
            2: "ConnectionError",  # closed without data
            3: "ValueError",  # not a number
            4: "ValueError",  # outside the configured range
            6: "TimeoutError",  # silent
        }
        for cycle, error_type in expected.items():
            with self.subTest(cycle=cycle):
                self.assertEqual(by_cycle[cycle]["status"], "failed")
                self.assertEqual(by_cycle[cycle]["error"]["type"], error_type)
        self.assertIn("returned no data", by_cycle[2]["error"]["message"])
        self.assertIn("outside the configured range", by_cycle[4]["error"]["message"])
        self.assertEqual(by_cycle[4]["value"], 150.0)

    def test_the_device_keeps_answering_after_each_fault(self):
        passed = [m["cycle"] for m in self.result["measurements"] if m["status"] == "passed"]
        self.assertEqual(passed, [1, 5])
        self.assertEqual(self.result["status"], "failed")

    def test_a_port_nobody_listens_on_is_a_refused_connection(self):
        with self.assertRaises(ConnectionRefusedError):
            request_current_from_ammeter(_free_port(), b"MEASURE", timeout=0.3)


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


class ScenarioTests(unittest.TestCase):
    """Scripted runs: results come from a JSON file, no emulator is started."""

    NAMES = ("greenlee", "entes", "circutor")

    def test_plan_places_explicit_and_random_faults(self):
        faults = [
            {"kind": "timeout", "at_cycle": 2},
            {"kind": "connection_error", "from_cycle": 4, "to_cycle": 6},
            {"kind": "empty_response", "cycles": [9, 10]},
            {"kind": "invalid_response", "times": 3},
        ]
        plan = build_fault_plan(faults, 20, seed=1, ammeter_type="entes")
        self.assertEqual(plan[2], "timeout")
        self.assertEqual({plan[c] for c in (4, 5, 6)}, {"connection_error"})
        self.assertEqual({plan[c] for c in (9, 10)}, {"empty_response"})
        self.assertEqual(list(plan.values()).count("invalid_response"), 3)
        self.assertEqual(plan, build_fault_plan(faults, 20, seed=1, ammeter_type="entes"))
        self.assertNotEqual(plan, build_fault_plan(faults, 20, seed=2, ammeter_type="entes"))
        self.assertNotEqual(plan, build_fault_plan(faults, 20, seed=1, ammeter_type="greenlee"))

    def test_invalid_scenarios_are_rejected_with_a_reason(self):
        good = {"kind": "timeout", "at_cycle": 1}
        cases = {
            "not an object": [],
            "unknown ammeter": _scenario(toaster={"faults": []}),
            "unknown fault kind": _scenario(greenlee={"faults": [{"kind": "smoke", "at_cycle": 1}]}),
            "two placements": _scenario(greenlee={"faults": [{"kind": "timeout", "at_cycle": 1, "times": 2}]}),
            "no placement": _scenario(greenlee={"faults": [{"kind": "timeout"}]}),
            "bad cycle": _scenario(greenlee={"faults": [{"kind": "timeout", "at_cycle": 0}]}),
            "reversed range": _scenario(greenlee={"faults": [{"kind": "timeout", "from_cycle": 5, "to_cycle": 2}]}),
            "unknown expectation": _scenario(greenlee={"faults": [good], "expect": {"mood": "good"}}),
            "bad expected status": _scenario(greenlee={"faults": [good], "expect": {"status": "meh"}}),
        }
        for label, scenario in cases.items():
            with self.subTest(label):
                with self.assertRaises(ValueError):
                    validate_scenario(scenario, self.NAMES)
        validate_scenario(_scenario(greenlee={"faults": [good]}), self.NAMES)
        for faults in ([{"kind": "timeout", "at_cycle": 99}],
                       [{"kind": "timeout", "at_cycle": 1}, {"kind": "empty_response", "at_cycle": 1}],
                       [{"kind": "timeout", "times": 30}]):
            with self.subTest(faults=faults):
                with self.assertRaises(ValueError):
                    build_fault_plan(faults, 20, seed=0, ammeter_type="greenlee")

    def test_every_fault_kind_fails_the_way_the_real_client_reports_it(self):
        faults = [
            {"kind": "connection_error", "at_cycle": 1},
            {"kind": "timeout", "at_cycle": 2},
            {"kind": "empty_response", "at_cycle": 3},
            {"kind": "invalid_response", "at_cycle": 4},
            {"kind": "out_of_range", "at_cycle": 5},
        ]
        framework = _scripted_framework(_scenario(greenlee={"faults": faults}), count=10)
        result = framework.run_test("greenlee")
        errors = {m["cycle"]: m["error"] for m in result["measurements"] if m["error"]}
        self.assertEqual(
            {c: e["type"] for c, e in errors.items()},
            {1: "ConnectionRefusedError", 2: "TimeoutError", 3: "ConnectionError",
             4: "ValueError", 5: "ValueError"},
        )
        self.assertIn("Connection refused", errors[1]["message"])
        self.assertIn("returned no data", errors[3]["message"])
        self.assertIn("outside the configured range", errors[5]["message"])
        self.assertEqual(
            [m["scenario_fault"] for m in result["measurements"][:5]],
            ["connection_error", "timeout", "empty_response", "invalid_response", "out_of_range"],
        )
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["statistics"]["failed"]["count"], 5)

    def test_unfaulted_readings_are_repeatable_and_inside_the_range(self):
        values = []
        for _ in range(2):
            framework = _scripted_framework(_scenario(entes={"faults": []}), count=8)
            result = framework.run_test("entes")
            values.append([m["value"] for m in result["measurements"]])
            self.assertEqual(result["status"], "passed")
        self.assertEqual(values[0], values[1])
        lower, upper = framework.config["ammeters"]["entes"]["current_range_a"]
        self.assertTrue(all(lower <= v <= upper for v in values[0]))

    def test_expectations_are_compared_with_the_result(self):
        faults = [{"kind": "timeout", "times": 2}]
        framework = _scripted_framework(
            _scenario(greenlee={"faults": faults, "expect": {"status": "failed", "failed": 2, "passed": 18}}),
            count=20,
        )
        result = framework.run_test("greenlee")
        self.assertTrue(result["expectation"]["ok"])
        wrong = check_expectations(result, {"failed": 3, "stopped_early": False, "attempts": 20})
        self.assertFalse(wrong["ok"])
        self.assertEqual({c["name"]: c["ok"] for c in wrong["checks"]},
                         {"attempts": True, "failed": False, "stopped_early": True})

    def test_consecutive_faults_stop_the_run_like_a_dead_device(self):
        faults = [{"kind": "connection_error", "from_cycle": 3, "to_cycle": 12}]
        framework = _scripted_framework(
            _scenario(entes={"faults": faults, "expect": {"stopped_early": True, "attempts": 7}}),
            count=20,
        )
        result = framework.run_test("entes")
        self.assertEqual(result["error"]["type"], "DeviceUnresponsive")
        self.assertTrue(result["expectation"]["ok"])

    def test_scenario_file_loads_and_drives_a_full_run_without_emulators(self):
        config = _count_mode_config()
        scenario = _scenario(
            greenlee={"faults": [{"kind": "timeout", "times": 2}],
                      "expect": {"status": "failed", "failed": 2}},
            entes={"faults": [], "expect": {"status": "passed"}},
            circutor={"faults": [], "expect": {"status": "passed"}},
        )
        with tempfile.TemporaryDirectory() as directory:
            config["result_management"]["output_directory"] = directory
            scenario_path = Path(directory) / "scenario.json"
            scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
            self.assertEqual(load_scenario(scenario_path, self.NAMES), scenario)
            with patch.object(run_tests, "start_emulator_fleet") as fleet, redirect_stdout(io.StringIO()):
                with patch.object(
                    run_tests, "AmmeterTestFramework",
                    side_effect=lambda path: AmmeterTestFramework(_write_config(directory, config)),
                ):
                    result = run_tests.main(scenario_path=scenario_path)
            fleet.assert_not_called()
            self.assertEqual(result["status"], "passed")
            self.assertTrue(result["scenario"]["expectations_met"])
            self.assertIsNone(result["test_suite"])
            saved = load_run(result["run_id"], directory)
            self.assertEqual(saved["scenario"]["name"], "test")
            self.assertTrue((Path(directory) / "html" / "latest_scenario.html").is_file())
            self.assertFalse((Path(directory) / "html" / "latest.html").exists())

            scenario["ammeters"]["entes"]["expect"] = {"status": "failed"}
            scenario_path.write_text(json.dumps(scenario), encoding="utf-8")
            with redirect_stdout(io.StringIO()), patch.object(
                run_tests, "AmmeterTestFramework",
                side_effect=lambda path: AmmeterTestFramework(_write_config(directory, config)),
            ):
                unmet = run_tests.main(scenario_path=scenario_path)
            self.assertEqual(unmet["status"], "failed")

    def test_scenario_report_is_marked_and_shows_the_expected_column(self):
        framework = _scripted_framework(
            _scenario(greenlee={"faults": [{"kind": "timeout", "times": 2}],
                                "expect": {"status": "failed", "failed": 5}}),
            count=10,
        )
        run = _run_result(framework.config)
        run["ammeters"]["greenlee"] = framework.run_test("greenlee")
        run["scenario"] = {"name": "test", "seed": 3, "expectations_met": False}
        report = render_run_report(run)
        data = _report_data(report)
        self.assertIn("Scenario run", report)
        self.assertIn('class="scenario"', report)
        self.assertEqual(data["run"]["scenario"]["name"], "test")
        greenlee = data["measurements"][0]
        failed_check = [c for c in greenlee["expectation"] if not c["ok"]][0]
        self.assertEqual(
            (failed_check["name"], failed_check["expected"], failed_check["actual"]),
            ("failed", "5", "2"),
        )
        self.assertFalse(data["unit_tests"]["ran"])
        real = _report_data(render_run_report(_run_result(framework.config)))
        self.assertIsNone(real["run"]["scenario"])
        self.assertEqual(real["measurements"][0]["expectation"], [])

    def test_scenario_runs_stay_out_of_the_comparison_with_real_runs(self):
        config = _count_mode_config()
        config["analysis"]["visualization"]["history_runs_to_compare"] = 3
        real, scripted = _run_result(config), _run_result(config)
        real["started_at"], scripted["started_at"] = "2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z"
        scripted["scenario"] = {"name": "x", "seed": 0, "expectations_met": True}
        latest = _run_result(config)
        latest["started_at"] = "2026-01-03T00:00:00Z"
        with tempfile.TemporaryDirectory() as directory:
            for run in (real, scripted):
                save_run(run, directory)
            report = generate_report(latest, directory).read_text(encoding="utf-8")
        self.assertIn(real["run_id"][:8], report)
        self.assertNotIn(scripted["run_id"][:8], report)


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
        data = _report_data(report)
        self.assertEqual(len(data["measurements"]), 3)
        for measurement in data["measurements"]:
            names = _trace_names(measurement)
            self.assertTrue(any("Moving average of last 5 passed readings" in n for n in names))
            self.assertTrue(any("1 standard deviation (passed readings)" in n for n in names))
            layout = measurement["figure"]["layout"]
            self.assertIn("Measurement cycle", layout["xaxis"]["title"]["text"])
            self.assertEqual(layout["yaxis"]["title"]["text"], "Current (A)")
        self.assertNotIn("Baseline projection", report)
        keys = [m["key"] for m in data["settings"]["metrics"]]
        self.assertIn("coefficient_of_variation_percent", keys)
        self.assertIn("How to read the graphs", report)
        self.assertIn("coefficient of variation", report)
        stats = data["measurements"][0]["stats"]
        self.assertEqual((stats["passed"], stats["failed"]), (3, 0))

        run["ammeters"]["greenlee"]["sampling"]["mode"] = "duration"
        sampling = _report_data(render_run_report(run))["measurements"][0]["sampling"]
        self.assertEqual(sampling["measured_rate_hz"], 2.0)

    def test_report_tables_and_graphs_follow_the_configuration(self):
        run = _run_result(_count_mode_config())
        analysis = run["configuration"]["analysis"]
        analysis["statistical_metrics"] = [
            "mean", "median", "standard_deviation", "minimum", "maximum",
        ]
        analysis["visualization"]["enabled"] = False
        data = _report_data(render_run_report(run))
        keys = [m["key"] for m in data["settings"]["metrics"]]
        self.assertNotIn("coefficient_of_variation_percent", keys)
        self.assertIn("median", keys)
        self.assertFalse(data["settings"]["charts"])
        self.assertTrue(all(m["figure"] is None for m in data["measurements"]))
        self.assertNotIn('<script src="plotly.min.js"', render_run_report(run))

        analysis["visualization"]["enabled"] = True
        analysis["statistical_metrics"] = list(analysis["statistical_metrics"]) + [
            "coefficient_of_variation_percent"
        ]
        with_everything = _report_data(render_run_report(run))
        self.assertTrue(all(m["figure"] for m in with_everything["measurements"]))
        keys = [m["key"] for m in with_everything["settings"]["metrics"]]
        self.assertIn("coefficient_of_variation_percent", keys)

    def test_configuration_rejects_unknown_statistics(self):
        config = _count_mode_config()
        config["analysis"]["statistical_metrics"] = list(
            config["analysis"]["statistical_metrics"]
        ) + ["kurtosis"]
        with self.assertRaisesRegex(ValueError, "unknown metric"):
            validate_config(config)

    def test_report_tool_lists_runs_and_rebuilds_the_report(self):
        run = _run_result(_count_mode_config())
        with tempfile.TemporaryDirectory() as directory:
            save_run(run, directory)
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(report_tool.main(["--results-dir", directory, "list"]), 0)
                self.assertEqual(report_tool.main(["--results-dir", directory, "render"]), 0)
                self.assertEqual(
                    report_tool.main(["--results-dir", directory, "render", "--run", "zzz"]), 2
                )
            self.assertIn(run["run_id"], output.getvalue())
            self.assertTrue((Path(directory) / "html" / "latest.html").is_file())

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
        data = _report_data(report)
        self.assertFalse(data["settings"]["plotly"])
        self.assertTrue(all(m["figure"] is None for m in data["measurements"]))
        self.assertNotIn('<script src="plotly.min.js"', report)
        self.assertIn("Plotly is not installed", report)
        self.assertEqual(data["measurements"][0]["stats"]["mean"], 0.3)

    def test_run_comparison_table_lists_each_run(self):
        config = _count_mode_config()
        first = _run_result(config)
        first["started_at"] = "2026-01-01T00:00:00Z"
        second = _run_result(config)
        second["started_at"] = "2026-01-02T00:00:00Z"
        second["ammeters"]["greenlee"]["measurements"][0]["value"] = 0.9
        data = _report_data(render_run_report(second, [first, second]))
        for measurement in data["measurements"]:
            self.assertEqual(len(measurement["history"]), 2)
        greenlee = data["measurements"][0]
        self.assertEqual(
            greenlee["history"][1]["label"], "2026-01-01 00:00:00 | " + first["run_id"][:8]
        )
        self.assertTrue(greenlee["history"][0]["latest"])
        self.assertTrue(any("Earlier run 2026-01-01 00:00:00" in n for n in _trace_names(greenlee)))
        single = _report_data(render_run_report(second))
        self.assertEqual(len(single["measurements"][0]["history"]), 1)

    def test_report_attaches_failed_readings_and_ammeter_logs_to_each_test(self):
        run = _run_result(_count_mode_config())
        framework = _scripted_framework(
            _scenario(greenlee={"faults": [{"kind": "timeout", "times": 2}]}), count=10
        )
        run["ammeters"]["greenlee"] = framework.run_test("greenlee")
        log_text = (
            "2026-01-01 00:00:00,000 INFO    run started\n"
            "2026-01-01 00:00:00,001 INFO    greenlee: sampling started\n"
            "2026-01-01 00:00:00,002 WARNING entes cycle 2 failed: boom\n"
            "2026-01-01 00:00:00,003 DEBUG   greenlee cycle 1: 0.5 A passed\n"
        )
        data = _report_data(render_run_report(run, log_text=log_text))
        greenlee, entes, circutor = data["measurements"]
        failed = [r for r in greenlee["readings"] if r["status"] == "failed"]
        self.assertEqual(len(failed), 2)
        self.assertEqual(greenlee["stats"]["failed"], 2)
        self.assertEqual(greenlee["log"], ["2026-01-01 00:00:00,001 INFO    greenlee: sampling started"])
        self.assertEqual(len(entes["log"]), 1)
        self.assertIn("entes cycle 2 failed", entes["log"][0])
        self.assertEqual(circutor["log"], [])
        self.assertEqual(len(data["log"]), 3)
        self.assertFalse(any(" DEBUG " in line for line in data["log"]))
        run["ammeters"]["entes"]["measurements"] = [1.0, 1.0, 50.0, 1.0]
        run["ammeters"]["entes"]["statistics"] = calculate_statistics(
            run["ammeters"]["entes"]["measurements"]
        )
        entes = _report_data(render_run_report(run))["measurements"][1]
        self.assertGreater(
            entes["stats"]["coefficient_of_variation_percent"],
            _report_data(render_run_report(run))["settings"]["cv_warning_percent"],
        )

    def test_unit_tests_are_grouped_under_the_ammeters_they_exercise(self):
        run = _run_result(_count_mode_config())
        run["test_suite"] = suite_runner.run_suite(
            suite=TestSuiteReportingTests._sample_suite(None)
        )
        run["test_suite"]["tests"][0]["devices"] = {"greenlee": "passed", "entes": "failed"}
        data = _report_data(render_run_report(run))
        self.assertTrue(data["unit_tests"]["ran"])
        self.assertEqual(len(data["unit_tests"]["tests"]), 3)
        self.assertEqual(
            data["unit_tests"]["tests"][0]["devices"], {"greenlee": "passed", "entes": "failed"}
        )
        self.assertEqual(data["unit_tests"]["tests"][1]["devices"], {})
        self.assertIn("function leavesFor", render_run_report(run))

    def test_report_shares_one_charts_library_and_links_the_json(self):
        run = _run_result(_count_mode_config())
        with tempfile.TemporaryDirectory() as directory:
            save_run(run, directory)
            report_path = generate_report(run, directory)
            report = report_path.read_text(encoding="utf-8")
            library = report_path.parent / "plotly.min.js"
            self.assertTrue(library.is_file())
        self.assertLess(len(report), 500_000)
        self.assertIn('<script src="plotly.min.js"', report)
        self.assertEqual(
            _report_data(report)["run"]["json_href"], f'../json/{run["run_id"]}.json'
        )

    def test_report_lists_the_findings_in_the_supplied_code(self):
        data = _report_data(render_run_report(_run_result(_count_mode_config())))
        findings = data["findings"]
        self.assertGreaterEqual(len(findings), 7)
        for finding in findings:
            self.assertEqual(
                set(finding), {"id", "severity", "title", "where", "problem", "fix"}
            )
            self.assertIn(finding["severity"], ("high", "medium", "low"))
            self.assertTrue(finding["problem"] and finding["fix"])
        self.assertEqual(len({f["id"] for f in findings}), len(findings))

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

        data = _report_data(render_run_report(second_run, [first_run, second_run]))
        self.assertEqual(len(data["measurements"]), 3)
        for measurement in data["measurements"]:
            titles = measurement["figure"]["layout"]["title"]["text"]
            self.assertIn("2026-01-02 00:00:00", titles)
            self.assertIn(second_run["run_id"][:8], titles)
            self.assertTrue(
                any(
                    "2026-01-01 00:00:00" in n and first_run["run_id"][:8] in n
                    for n in _trace_names(measurement)
                )
            )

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
        data = _report_data(report)
        self.assertEqual(data["run"]["runs_in_graphs"], 2)
        for measurement in data["measurements"]:
            labels = " ".join(h["label"] for h in measurement["history"])
            self.assertNotIn("2026-01-01", labels)
            self.assertIn("2026-01-02 00:00:00", labels)
            self.assertIn("2026-01-03 00:00:00", labels)

    def test_runner_archives_json_and_generates_html(self):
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
        data = _report_data(report)
        self.assertEqual(len(data["log"]), 2)
        self.assertIn("greenlee: sampling started", data["log"][0])
        self.assertIn("cycle 2 failed: <b>boom</b>", data["log"][1])
        self.assertEqual(data["measurements"][0]["log"], data["log"])
        self.assertNotIn("<b>boom</b>", report)  # never raw markup in the page
        self.assertNotIn("cycle 1: 0.5 A passed", report)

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
        without = _report_data(render_run_report(run))
        self.assertFalse(without["unit_tests"]["ran"])
        self.assertIn("The unit tests were not run", render_run_report(run))

        run["test_suite"] = suite_runner.run_suite(suite=self._sample_suite())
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
