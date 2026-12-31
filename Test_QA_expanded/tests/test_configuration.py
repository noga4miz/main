"""Configuration validation."""
import copy
import unittest
from main import start_emulators
from src.utils.config import load_config, validate_config
from support import _count_mode_config, negative_test


class ConfigurationTests(unittest.TestCase):
    def test_default_configuration_contains_all_devices(self):
        config = load_config()
        self.assertEqual(set(config["ammeters"]), {"greenlee", "entes", "circutor"})

    @negative_test
    def test_count_mode_rejects_duration_settings(self):
        config = copy.deepcopy(load_config())
        config["testing"]["sampling"]["total_duration_seconds"] = 10
        with self.assertRaisesRegex(ValueError, "Count mode"):
            validate_config(config)

    @negative_test
    def test_measurement_count_must_be_an_integer(self):
        config = _count_mode_config()
        for invalid_count in (True, 50.0, 1):
            with self.subTest(invalid_count=invalid_count):
                config["testing"]["sampling"]["measurements_count"] = invalid_count
                with self.assertRaisesRegex(ValueError, "measurements_count"):
                    validate_config(config)

    @negative_test
    def test_history_comparison_limit_is_capped_at_five(self):
        config = _count_mode_config()
        config["analysis"]["visualization"]["history_runs_to_compare"] = 6
        with self.assertRaisesRegex(ValueError, "in 1..5"):
            validate_config(config)

    @negative_test
    def test_translation_widget_must_be_a_boolean(self):
        config = _count_mode_config()
        config["analysis"]["translation_widget"] = "yes"
        with self.assertRaisesRegex(ValueError, "translation_widget"):
            validate_config(config)

    @negative_test
    def test_invalid_port_is_rejected(self):
        config = _count_mode_config()
        config["ammeters"]["greenlee"]["port"] = 0
        with self.assertRaisesRegex(ValueError, "port must be in"):
            validate_config(config)

    @negative_test
    def test_emulator_command_must_match_device(self):
        config = _count_mode_config()
        config["ammeters"]["greenlee"]["command"] = "WRONG_COMMAND"
        with self.assertRaisesRegex(ValueError, "does not match its emulator"):
            start_emulators(config)


if __name__ == "__main__":
    unittest.main()
