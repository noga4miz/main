import socket
import threading
import time
import random
from threading import Event
from typing import Optional
from abc import ABC, abstractmethod

NotImplementedErrorMsg = "Subclasses must implement this property."

# Server-side faults a test can switch on to see how the client copes.
EMULATOR_FAULTS = ("timeout", "empty_response", "invalid_response", "out_of_range")


class AmmeterEmulatorBase(ABC):
    def __init__(self, port: int):
        self.port = port
        random.seed(time.time())  # Seed the random number generator for each instance
        self.fault: Optional[str] = None
        self.fault_value: Optional[float] = None
        self.slow_seconds = 6.0
        self._stop_requested = Event()
        self._wake = Event()  # ends a slow reply early
        self._thread: Optional[threading.Thread] = None

    # ---- control: lets a test turn the device off/on and make it misbehave

    def start(self, startup_timeout: float = 5.0) -> None:
        """Start the server in a background thread and wait until it listens."""
        if self.is_running:
            return
        ready = Event()
        self._stop_requested.clear()
        self._thread = threading.Thread(
            target=self.start_server, kwargs={"ready_event": ready}, daemon=True
        )
        self._thread.start()
        if not ready.wait(startup_timeout):
            raise TimeoutError(
                f"{self.__class__.__name__} server did not start in time"
            )

    def stop(self, timeout: float = 5.0) -> None:
        """Stop listening; new connections are then refused. Safe to repeat."""
        self._stop_requested.set()
        self._wake.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout)

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_fault(self, kind: str, value: Optional[float] = None) -> None:
        """Make the device answer wrongly until `clear_fault` is called.

        timeout: no reply for `slow_seconds`; empty_response: close without a
        reply; invalid_response: a reply that is not a number; out_of_range:
        reply with `value`.
        """
        if kind not in EMULATOR_FAULTS:
            raise ValueError(
                f"Unknown emulator fault '{kind}'. Choose one of: "
                + ", ".join(EMULATOR_FAULTS)
            )
        if kind == "out_of_range" and value is None:
            raise ValueError("out_of_range needs a value")
        self.fault = kind
        self.fault_value = value

    def clear_fault(self) -> None:
        self.fault = None
        self.fault_value = None
        self._wake.set()  # a reply being held back is dropped at once

    # ---- server

    def start_server(self, ready_event: Optional[Event] = None):
        """
        Starts the server to listen for client requests.
        The server runs until `stop()` is called, handling one client at a time.
        """
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('localhost', self.port))
            s.listen()
            s.settimeout(0.05)  # wake regularly to notice stop()
            print(f"{self.__class__.__name__} is running on port {self.port}")
            if ready_event is not None:
                ready_event.set()
            while not self._stop_requested.is_set():
                try:
                    conn, addr = s.accept()
                except socket.timeout:
                    continue
                with conn:
                    print(f"Connected by {addr}")
                    try:
                        self._handle(conn)
                    except OSError:
                        pass  # the client gave up, e.g. after its timeout

    def _handle(self, conn: socket.socket) -> None:
        data = conn.recv(1024)
        if not data:
            return
        if data != self.get_current_command:
            conn.sendall(b"ERROR: unsupported command")
            return
        fault = self.fault
        if fault == "empty_response":
            return  # closing the connection without a reply
        if fault == "invalid_response":
            conn.sendall(b"ERROR: simulated device fault")
            return
        if fault == "timeout":
            self._wake.clear()
            if self.fault == "timeout":  # not cleared in the meantime
                self._wake.wait(self.slow_seconds)
            return
        if fault == "out_of_range":
            conn.sendall(str(self.fault_value).encode('utf-8'))
            return
        # Call the specific measure_current() method defined in subclasses
        current = self.measure_current()
        conn.sendall(str(current).encode('utf-8'))

    @property
    @abstractmethod
    def get_current_command(self) -> bytes:
        """
        This property must be implemented by each subclass to provide the specific
        command to get the current measurement.
        """
        raise NotImplementedError(NotImplementedErrorMsg)

    @abstractmethod
    def measure_current(self) -> float:
        """
        This method must be implemented by each subclass to provide the specific
        logic for current measurement.
        """
        raise NotImplementedError(NotImplementedErrorMsg)
