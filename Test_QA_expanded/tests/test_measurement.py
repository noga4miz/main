"""Sampling, errors and statistics, with the network mocked."""
import tempfile
import unittest
from Ammeters.client import request_current_from_ammeter
from src.testing.test_framework import AmmeterTestFramework, calculate_statistics
from src.utils.config import validate_config
from types import SimpleNamespace
from unittest.mock import patch
from support import _count_mode_config, _write_config, negative_test


class MeasurementTests(unittest.TestCase):
    @negative_test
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

    @negative_test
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

    @negative_test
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

    @negative_test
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

    @negative_test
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

    @negative_test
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

    @negative_test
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

    @negative_test
    def test_count_mode_rejects_non_positive_frequency(self):
        config = _count_mode_config()
        config["testing"]["sampling"]["sampling_frequency_hz"] = 0
        with self.assertRaisesRegex(ValueError, "sampling_frequency_hz"):
            validate_config(config)


if __name__ == "__main__":
    unittest.main()
