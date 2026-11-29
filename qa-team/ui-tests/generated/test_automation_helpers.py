"""Focused regressions for shared UI action logging and exception behavior."""

import json
from contextlib import nullcontext
from unittest.mock import Mock, patch

import pytest

from ui_automation import UiAutomation


@pytest.fixture
def automation(tmp_path):
    logger = Mock()
    instance = UiAutomation(object(), "http://example.test", tmp_path, logger=logger)
    logger.info.reset_mock()
    return instance, logger


def action_record(logger):
    return json.loads(logger.info.call_args.args[1])


def test_perform_logs_success_with_expectation_and_actual(automation):
    instance, logger = automation
    with patch(
        "ui_automation.allure.step", return_value=nullcontext()
    ):
        result = instance._perform("Click submit", "clicked", lambda: "done")

    assert result == "done"
    assert action_record(logger) == {
        "action": "Click submit",
        "actual": "completed",
        "expected": "clicked",
        "outcome": "PASS",
    }


def test_perform_logs_failure_and_preserves_original_exception(automation):
    instance, logger = automation
    failure = RuntimeError("click timed out")

    def fail():
        raise failure

    with (
        patch(
            "ui_automation.allure.step",
            return_value=nullcontext(),
        ),
        pytest.raises(RuntimeError) as raised,
    ):
        instance._perform("Click submit", "clicked", fail)

    assert raised.value is failure
    record = action_record(logger)
    assert record["expected"] == "clicked"
    assert record["outcome"] == "FAIL"
    assert "click timed out" in record["actual"]


def test_verify_logs_failure_without_replacing_assertion(automation):
    instance, logger = automation
    failure = AssertionError("element was hidden")

    def fail():
        raise failure

    with (
        patch(
            "ui_automation.allure.step",
            return_value=nullcontext(),
        ),
        pytest.raises(AssertionError) as raised,
    ):
        instance._verify("Verify panel", "visible", fail)

    assert raised.value is failure
    record = action_record(logger)
    assert record["expected"] == "visible"
    assert record["outcome"] == "FAIL"
    assert "element was hidden" in record["actual"]
