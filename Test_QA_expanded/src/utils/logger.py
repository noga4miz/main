import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Union

from .config import PROJECT_ROOT

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"


def logs_directory(output_directory: Union[str, Path] = "results") -> Path:
    """Directory for log files, next to the `json` and `html` result folders."""
    directory = Path(output_directory)
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory
    return directory / "logs"


class TestLogger:
    """Logger that writes one log file per test run.

    The file gets every message from DEBUG up. Call `close()` when the run ends.
    """

    __test__ = False  # not a test class, despite the name

    def __init__(
        self,
        test_name: str,
        output_directory: Union[str, Path] = "results",
    ):
        self._test_name = test_name
        self.log_directory = logs_directory(output_directory)
        self.log_directory.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        self.log_path = self.log_directory / f"{timestamp}_{test_name}.log"
        self.logger = self._setup_logger()

    def _setup_logger(self) -> logging.Logger:
        # A unique name per log file, so two runs never share handlers.
        logger = logging.getLogger(f"ammeter_test.{self.log_path.name}")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        formatter = logging.Formatter(LOG_FORMAT)
        formatter.converter = time.gmtime  # same clock (UTC) as the report

        file_handler = logging.FileHandler(self.log_path, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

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
