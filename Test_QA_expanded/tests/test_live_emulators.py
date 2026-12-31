"""Tests against real emulators on free ports, including a misbehaving server."""
import copy
import io
import main as ammeter_main
import socket
import tempfile
import threading
import time
import unittest
from Ammeters.Greenlee_Ammeter import GreenleeAmmeter
from Ammeters.client import request_current_from_ammeter
from contextlib import redirect_stdout
from src.testing.test_framework import AmmeterTestFramework
from unittest.mock import patch
from support import _count_mode_config, _write_config, negative_test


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

    @negative_test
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

    @negative_test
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

    @negative_test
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

    @negative_test
    def test_the_device_keeps_answering_after_each_fault(self):
        passed = [m["cycle"] for m in self.result["measurements"] if m["status"] == "passed"]
        self.assertEqual(passed, [1, 5])
        self.assertEqual(self.result["status"], "failed")

    @negative_test
    def test_a_port_nobody_listens_on_is_a_refused_connection(self):
        with self.assertRaises(ConnectionRefusedError):
            request_current_from_ammeter(_free_port(), b"MEASURE", timeout=0.3)


if __name__ == "__main__":
    unittest.main()
