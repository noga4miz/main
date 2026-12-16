import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"


def logs_directory(output_directory: Union[str, Path] = "results") -> Path:
    """Directory for log files, next to the `json` and `html` result folders."""
    directory = Path(output_directory)
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    return directory / "logs"


class TestLogger:
    """Logger that writes one log file per test run.

    The file gets every message from DEBUG up; the console (off by default)
    shows INFO and above. Call `close()` when the run ends.
    """

    __test__ = False  # not a test class, despite the name

    def __init__(
        self,
        test_name: str,
        output_directory: Union[str, Path] = "results",
        console: bool = False,
    ):
        self._test_name = test_name
        self.log_directory = logs_directory(output_directory)
        self.log_directory.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.log_path = self.log_directory / f"{timestamp}_{test_name}.log"
        self.logger = self._setup_logger(console)

    def _setup_logger(self, console: bool) -> logging.Logger:
        # A unique name per log file, so two runs never share handlers.
        logger = logging.getLogger(f"ammeter_test.{self.log_path.name}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        formatter = logging.Formatter(LOG_FORMAT)

        file_handler = logging.FileHandler(self.log_path, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

        if console:
            console_handler = logging.StreamHandler(sys.stdout)
            console_handler.setLevel(logging.INFO)
            console_handler.setFormatter(formatter)
            logger.addHandler(console_handler)
        return logger

    def info(self, message: str):
        self.logger.info(message)

    def error(self, message: str):
        self.logger.error(message)

    def debug(self, message: str):
        self.logger.debug(message)

    def warning(self, message: str):
        self.logger.warning(message)

    def close(self):
        for handler in list(self.logger.handlers):
            handler.close()
            self.logger.removeHandler(handler)
