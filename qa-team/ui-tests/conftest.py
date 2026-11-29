"""Shared pytest/Playwright configuration for QA UI runs.

The pytest-playwright plugin owns the browser, context, and ``page`` fixture
lifecycle. Select the browser and launch mode with its CLI options, and pass
the application URL with ``--base-url``.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from pathlib import Path

import allure
import pytest


DEFAULT_VIEWPORT = {"width": 1440, "height": 900}


def pytest_addoption(parser: pytest.Parser) -> None:
    """Configure the per-run artifacts and optional desktop viewport."""
    parser.addoption(
        "--ui-run-dir",
        action="store",
        default=None,
        help="Directory for this UI run's log and screenshots.",
    )
    parser.addoption(
        "--ui-viewport-size",
        nargs=2,
        type=int,
        metavar=("WIDTH", "HEIGHT"),
        default=None,
        help="Override the browser viewport for the UI run.",
    )


@pytest.fixture(scope="session")
def ui_run_dir(pytestconfig: pytest.Config) -> Path:
    """Create the per-run output directory, unless one was specified."""
    configured_dir = pytestconfig.getoption("--ui-run-dir")
    if configured_dir:
        run_dir = Path(configured_dir).expanduser()
    else:
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        run_dir = Path(__file__).resolve().parent.parent / "qa-runs" / f"ui-{run_id}"

    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir.resolve()


@pytest.fixture(scope="session")
def ui_log_file(ui_run_dir: Path) -> Path:
    return ui_run_dir / "ui-test.log"


@pytest.fixture(scope="session", autouse=True)
def configure_ui_run_logging(ui_log_file: Path):
    """Write structured step records to a fresh log for this pytest process."""
    logger = logging.getLogger("qa.ui")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    handler = logging.FileHandler(ui_log_file, encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    logger.addHandler(handler)
    logger.info("UI run started; log_file=%s", ui_log_file)

    yield

    logger.info("UI run finished")
    handler.flush()
    logger.removeHandler(handler)
    handler.close()


@pytest.fixture(autouse=True)
def attach_ui_log_to_allure(ui_log_file: Path):
    """Attach the completed per-run log to each test's Allure result."""
    yield

    for handler in logging.getLogger("qa.ui").handlers:
        handler.flush()
    if ui_log_file.is_file():
        allure.attach.file(
            str(ui_log_file),
            name="UI run log",
            attachment_type=allure.attachment_type.TEXT,
        )


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args, pytestconfig: pytest.Config):
    """Keep the CLI viewport if supplied; otherwise use a stable desktop view."""
    context_args = dict(browser_context_args)
    viewport_size = pytestconfig.getoption("--ui-viewport-size")
    if viewport_size:
        context_args["viewport"] = {
            "width": viewport_size[0],
            "height": viewport_size[1],
        }
    else:
        context_args.setdefault("viewport", DEFAULT_VIEWPORT.copy())
    return context_args


@pytest.fixture
def ui_browser_config(
    browser_name: str,
    browser_context_args: dict,
    pytestconfig: pytest.Config,
) -> dict:
    """Expose the effective pytest-playwright browser settings for run logs."""
    return {
        "browser_name": browser_name,
        "headless": not pytestconfig.getoption("--headed"),
        "viewport": browser_context_args.get("viewport"),
    }
