"""What the configuration tests share: run a configuration and check it."""
import copy
import io
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from main import start_emulator_fleet
from src.testing.test_framework import AmmeterTestFramework, run_all
from src.utils.config import load_config

# The number of readings most tests ask for.
READINGS = 50
# Allowed timing error, to absorb scheduler jitter.
SECONDS_TOLERANCE = 0.5
RATE_TOLERANCE = 0.05

# Ports on which emulators already run in this process.
served_ports: set = set()
# One record per test and ammeter; the run report is built from these.
records: List[Dict[str, Any]] = []


def changed_config(changes: Dict[str, Any]) -> Dict[str, Any]:
    """config/config.yaml with dotted-path `changes` applied."""
    config = copy.deepcopy(load_config())
    for path, value in changes.items():
        *parents, key = path.split(".")
        target = config
        for parent in parents:
            target = target[parent]
        target[key] = value
    return config


def framework_for(config: Dict[str, Any]) -> AmmeterTestFramework:
    """Build the framework from a file, so it is validated like any config."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "config.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        return AmmeterTestFramework(path)


def serve(config: Dict[str, Any]) -> None:
    ports = {settings["port"] for settings in config["ammeters"].values()}
    if not ports <= served_ports:
        start_emulator_fleet(config)
        served_ports.update(ports)


def check(name: str, expected: Any, actual: Any, ok: bool) -> Dict[str, Any]:
    return {"name": name, "expected": expected, "actual": actual, "ok": ok}


def check_result(
    result: Dict[str, Any],
    sampling: Dict[str, Any],
    status: str,
    attempts: int,
    stopped_early: Optional[bool],
) -> List[Dict[str, Any]]:
    """Compare one ammeter's run with what the test expects."""
    attempted = result["sampling"]["attempted_count"]
    # A duration run may gain or lose one reading at the edge of the window.
    slack = 1 if sampling["mode"] == "duration" else 0
    checks = [
        check("status", status, result["status"], result["status"] == status),
        check("readings", attempts, attempted, abs(attempted - attempts) <= slack),
    ]
    if stopped_early is not None:
        stopped = result["sampling"]["stopped_early"]
        checks.append(
            check("stopped early", stopped_early, stopped, stopped == stopped_early)
        )
    frequency = sampling["sampling_frequency_hz"]
    if frequency and status == "passed":
        elapsed = result["sampling"]["elapsed_seconds"]
        wanted = (
            sampling["total_duration_seconds"]
            if sampling["mode"] == "duration"
            else (attempts - 1) / frequency
        )
        rate = result["sampling"]["actual_sampling_frequency_hz"]
        checks.append(check(
            "run time (s)", round(wanted, 2), round(elapsed, 2),
            abs(elapsed - wanted) <= SECONDS_TOLERANCE,
        ))
        checks.append(check(
            "rate (Hz)", round(frequency, 3), None if rate is None else round(rate, 3),
            rate is not None and math.isclose(rate, frequency, rel_tol=RATE_TOLERANCE),
        ))
    return checks


class ConfigTestCase(unittest.TestCase):
    """Base class: `run_config` measures and checks, `assert_refused` rejects."""

    def _record(self, device: Optional[str], ok: bool, changes: Dict[str, Any], **extra):
        method = self.id().rsplit(".", 1)[-1]
        records.append({
            "id": f"config-{method}-{device or 'all'}",
            "device": device,
            "name": self.shortDescription() or method,
            "status": "passed" if ok else "failed",
            "duration": None,
            "changes": yaml.safe_dump(changes),
            **extra,
        })

    def run_config(
        self,
        changes: Optional[Dict[str, Any]] = None,
        *,
        sampling: Optional[Dict[str, Any]] = None,
        status: str = "passed",
        attempts: int = READINGS,
        stopped_early: Optional[bool] = None,
    ) -> None:
        """Run every ammeter with a changed configuration and check the result.

        `sampling` replaces keys of testing.sampling; `changes` are dotted paths.
        """
        changes = dict(changes or {})
        changes.update(
            {f"testing.sampling.{key}": value for key, value in (sampling or {}).items()}
        )
        config = changed_config(changes)
        framework = framework_for(config)
        # The emulators print every reading; keep the console for the verdicts.
        with redirect_stdout(io.StringIO()):
            serve(framework.config)
            results = run_all(framework, config["ammeters"])

        settings = config["testing"]["sampling"]
        problems = []
        for device, result in results.items():
            checks = check_result(result, settings, status, attempts, stopped_early)
            self._record(
                device,
                all(item["ok"] for item in checks),
                changes,
                duration=result["sampling"]["elapsed_seconds"],
                frequency_hz=settings["sampling_frequency_hz"],
                checks=checks,
                readings=[
                    {key: reading[key] for key in ("cycle", "sample_time_seconds", "value", "status", "error")}
                    for reading in result["measurements"]
                ],
            )
            problems += [
                f"{device} {item['name']}: expected {item['expected']}, got {item['actual']}"
                for item in checks if not item["ok"]
            ]
        if problems:
            self.fail("; ".join(problems))

    def assert_refused(self, changes: Dict[str, Any], reason: str) -> None:
        """The configuration must be rejected, for `reason`, before measuring."""
        try:
            framework = framework_for(changed_config(changes))
            # A wrong command is only detected when the emulators are started.
            start_emulator_fleet(framework.config)
        except ValueError as exc:
            ok = reason in str(exc)
            self._record(None, ok, changes, message=str(exc))
            if not ok:
                self.fail(f"Refused for another reason: {exc} (expected: {reason})")
            return
        message = "The configuration was accepted"
        self._record(None, False, changes, message=message)
        self.fail(message)


class _Progress(unittest.TestResult):
    """Print a verdict per test, and record the tests that crashed."""

    def _say(self, verdict: str, test: unittest.TestCase) -> None:
        kind = "Negative test" if type(test).__name__ == "NegativeTests" else "Config test"
        name = test.shortDescription() or test.id()
        # A test that measured has one record per ammeter: one line for each.
        prefix = f"config-{test.id().rsplit('.', 1)[-1]}-"
        rows = [r for r in records if r["device"] and r["id"].startswith(prefix)]
        for row in rows:
            print(f"{kind} {row['status'].upper()} [{row['device'].upper()}]: {name}", flush=True)
        if not rows:
            print(f"{kind} {verdict}: {name}", flush=True)

    def addSuccess(self, test) -> None:
        self._say("PASSED", test)

    def addFailure(self, test, err) -> None:
        super().addFailure(test, err)
        self._say("FAILED", test)
        print(f"  {err[1]}")

    def addError(self, test, err) -> None:
        super().addError(test, err)
        self._say("FAILED", test)
        print(f"  {err[1]!r}")
        test._record(None, False, {}, message=repr(err[1]))


def run_matrix(ports_in_use: set) -> List[Dict[str, Any]]:
    """Run the configuration tests and return their records."""
    from config_tests import test_matrix

    suite = unittest.defaultTestLoader.loadTestsFromModule(test_matrix)
    served_ports.update(ports_in_use)
    records.clear()
    suite.run(_Progress())
    return list(records)
