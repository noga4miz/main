"""One test per configuration, against the real emulators (about 2 minutes).

  python -m examples.run_tests                    # with the run report and graphs
  python -m unittest config_tests.test_matrix     # tests only
  python -m unittest config_tests.test_matrix -k duration
"""
from config_tests.support import READINGS, ConfigTestCase
from src.utils.config import load_config

# Failed requests in a row after which config.yaml stops a device.
FAILURE_LIMIT = load_config()["testing"]["max_consecutive_failures"]

# Nothing the emulators return fits in this range.
IMPOSSIBLE_RANGE = {
    f"ammeters.{name}.current_range_a": [1000, 1001]
    for name in ("greenlee", "entes", "circutor")
}


def count(readings, frequency_hz=None):
    return {"mode": "count", "measurements_count": readings,
            "sampling_frequency_hz": frequency_hz}


def duration(seconds, frequency_hz):
    return {"mode": "duration", "measurements_count": None,
            "total_duration_seconds": seconds, "sampling_frequency_hz": frequency_hz}


class CountModeTests(ConfigTestCase):
    def test_count_slow_50_in_one_minute(self):
        """count: 50 readings in about a minute"""
        self.run_config(sampling=count(READINGS, READINGS / 60))

    def test_count_50_in_10_seconds(self):
        """count: 50 readings in about 10 seconds"""
        self.run_config(sampling=count(READINGS, 5))

    def test_count_as_fast_as_possible(self):
        """count: 50 readings with no pacing"""
        self.run_config(sampling=count(READINGS))

    def test_count_minimum(self):
        """count: the smallest allowed number of readings"""
        self.run_config(sampling=count(2), attempts=2)


class DurationModeTests(ConfigTestCase):
    def test_duration_10_seconds_5_hz(self):
        """duration: 10 seconds at 5 Hz"""
        self.run_config(sampling=duration(10, 5), attempts=50)

    def test_duration_30_seconds_1_hz(self):
        """duration: 30 seconds at 1 Hz"""
        self.run_config(sampling=duration(30, 1), attempts=30)

    def test_duration_2_seconds_50_hz(self):
        """duration: 2 seconds at a high rate (50 Hz)"""
        self.run_config(sampling=duration(2, 50), attempts=100)


class DeviceSettingTests(ConfigTestCase):
    def test_other_ports(self):
        """emulators on other ports"""
        self.run_config({
            "ammeters.greenlee.port": 5100,
            "ammeters.entes.port": 5101,
            "ammeters.circutor.port": 5102,
        }, sampling=count(READINGS))


class NegativeTests(ConfigTestCase):
    """Negative tests: the input is wrong on purpose.

    A test passes only when the system reacts as it should: the readings fail,
    or the configuration is refused before anything is measured.
    """

    def test_out_of_range_stops_after_five(self):
        """range nothing fits in: stopped after 5 failures"""
        self.run_config(IMPOSSIBLE_RANGE, sampling=count(READINGS), status="failed",
                        attempts=FAILURE_LIMIT, stopped_early=True)

    def test_out_of_range_without_the_limit(self):
        """the same range with the failure limit turned off"""
        self.run_config(
            {**IMPOSSIBLE_RANGE, "testing.max_consecutive_failures": None},
            sampling=count(READINGS), status="failed", stopped_early=False,
        )

    def test_refused_count_with_a_duration(self):
        """refused: count with a duration"""
        self.assert_refused({"testing.sampling.total_duration_seconds": 10},
                            "Count mode cannot also define")

    def test_refused_count_of_one(self):
        """refused: a count of one"""
        self.assert_refused({"testing.sampling.measurements_count": 1},
                            "integer of at least 2")

    def test_refused_duration_without_a_frequency(self):
        """refused: duration without a frequency"""
        self.assert_refused({
            "testing.sampling.mode": "duration",
            "testing.sampling.measurements_count": None,
            "testing.sampling.total_duration_seconds": 10,
        }, "sampling_frequency_hz' must be a positive number")

    def test_refused_negative_frequency(self):
        """refused: a negative frequency"""
        self.assert_refused({"testing.sampling.sampling_frequency_hz": -1},
                            "must be a positive number")

    def test_refused_unknown_mode(self):
        """refused: an unknown mode"""
        self.assert_refused({"testing.sampling.mode": "forever"},
                            "must be 'count' or 'duration'")

    def test_refused_wrong_command(self):
        """refused: a command the emulator does not know"""
        self.assert_refused({"ammeters.entes.command": "MEASURE_ENTES"},
                            "does not match its emulator")
