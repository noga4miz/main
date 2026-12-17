"""Scripted ("scenario") runs: results come from a JSON file, not from devices.

A scenario says, per ammeter, which faults happen in which cycles and what
result is expected. The framework runs unchanged; only the network request is
replaced by `ScenarioPlayer.request`, which returns a reading or fails exactly
as the real client does (it even uses the client's own reply parser). No
emulator is started.

    {
      "name": "all failure kinds",
      "seed": 7,
      "ammeters": {
        "greenlee": {
          "faults": [{"kind": "timeout", "times": 3},
                     {"kind": "out_of_range", "cycles": [10, 11]}],
          "expect": {"status": "failed", "failed": 5}
        },
        "entes": {
          "faults": [{"kind": "connection_error", "from_cycle": 10, "to_cycle": 15}],
          "expect": {"status": "failed", "stopped_early": true}
        },
        "circutor": {"faults": [], "expect": {"status": "passed"}}
      }
    }

A fault names its cycles with exactly one of: `times` (that many random
cycles, repeatable through `seed`), `cycles` (a list), `at_cycle`, or
`from_cycle` with `to_cycle`. `expect` may hold: status, attempts, passed,
failed, stopped_early. `name` and `description` are free text shown in the
report; `seed` (whole number, default 0) makes random choices repeatable.
"""
import errno
import json
import random
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Union

from Ammeters.client import parse_measurement
from .faults import FAULT_KINDS

PLACEMENT_KEYS = ("times", "cycles", "at_cycle", "from_cycle")
EXPECTATION_KEYS = ("status", "attempts", "passed", "failed", "stopped_early")


def _whole_number(value: Any, name: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f"Scenario {name} must be a whole number of at least {minimum}")
    return value


def _validate_fault(fault: Any, where: str) -> None:
    if not isinstance(fault, dict):
        raise ValueError(f"Scenario {where}: each fault must be a mapping")
    if fault.get("kind") not in FAULT_KINDS:
        raise ValueError(
            f"Scenario {where}: kind must be one of {', '.join(FAULT_KINDS)}"
        )
    given = [key for key in PLACEMENT_KEYS if key in fault]
    if len(given) != 1:
        raise ValueError(
            f"Scenario {where}: give exactly one of times, cycles, at_cycle, "
            "from_cycle/to_cycle"
        )
    key = given[0]
    if key == "times":
        _whole_number(fault["times"], f"{where} times")
    elif key == "cycles":
        cycles = fault["cycles"]
        if not isinstance(cycles, list) or not cycles:
            raise ValueError(f"Scenario {where}: cycles must be a non-empty list")
        for cycle in cycles:
            _whole_number(cycle, f"{where} cycle")
    elif key == "at_cycle":
        _whole_number(fault["at_cycle"], f"{where} at_cycle")
    else:
        first = _whole_number(fault["from_cycle"], f"{where} from_cycle")
        last = _whole_number(fault.get("to_cycle"), f"{where} to_cycle")
        if first > last:
            raise ValueError(f"Scenario {where}: from_cycle must not exceed to_cycle")


def validate_scenario(scenario: Any, ammeters: Iterable[str]) -> None:
    known = list(ammeters)
    if not isinstance(scenario, dict):
        raise ValueError("A scenario must be a JSON object")
    seed = scenario.get("seed", 0)
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("Scenario seed must be an integer")
    if not isinstance(scenario.get("description", ""), str):
        raise ValueError("Scenario description must be text")
    devices = scenario.get("ammeters")
    if not isinstance(devices, dict) or not devices:
        raise ValueError("Scenario needs an 'ammeters' object")
    for name, entry in devices.items():
        if name not in known:
            raise ValueError(f"Scenario ammeter '{name}' is not one of {', '.join(known)}")
        if not isinstance(entry, dict):
            raise ValueError(f"Scenario ammeter '{name}' must be an object")
        faults = entry.get("faults", [])
        if not isinstance(faults, list):
            raise ValueError(f"Scenario {name}: faults must be a list")
        for fault in faults:
            _validate_fault(fault, name)
        expect = entry.get("expect", {})
        if not isinstance(expect, dict) or set(expect) - set(EXPECTATION_KEYS):
            raise ValueError(
                f"Scenario {name}: expect may only contain {', '.join(EXPECTATION_KEYS)}"
            )
        if "status" in expect and expect["status"] not in ("passed", "failed"):
            raise ValueError(f"Scenario {name}: expect.status must be passed or failed")


def load_scenario(path: Union[str, Path], ammeters: Iterable[str]) -> Dict[str, Any]:
    with Path(path).open(encoding="utf-8") as scenario_file:
        scenario = json.load(scenario_file)
    validate_scenario(scenario, ammeters)
    return scenario


def build_fault_plan(
    faults: List[Mapping[str, Any]],
    total_cycles: int,
    seed: Any,
    ammeter_type: str,
) -> Dict[int, str]:
    """Return {cycle: fault kind}. Explicit cycles first, then random ones."""
    plan: Dict[int, str] = {}

    def place(cycle: int, kind: str) -> None:
        if cycle > total_cycles:
            raise ValueError(
                f"Scenario {ammeter_type}: cycle {cycle} is beyond the "
                f"{total_cycles} readings of this run"
            )
        if cycle in plan:
            raise ValueError(f"Scenario {ammeter_type}: cycle {cycle} has two faults")
        plan[cycle] = kind

    for fault in faults:
        if "cycles" in fault:
            for cycle in fault["cycles"]:
                place(cycle, fault["kind"])
        elif "at_cycle" in fault:
            place(fault["at_cycle"], fault["kind"])
        elif "from_cycle" in fault:
            for cycle in range(fault["from_cycle"], fault["to_cycle"] + 1):
                place(cycle, fault["kind"])

    rng = random.Random(f"{seed}:{ammeter_type}:plan")
    for fault in faults:
        if "times" not in fault:
            continue
        free = [c for c in range(1, total_cycles + 1) if c not in plan]
        if fault["times"] > len(free):
            raise ValueError(
                f"Scenario {ammeter_type}: {fault['times']} random faults do not "
                f"fit in the {len(free)} free cycles"
            )
        for cycle in sorted(rng.sample(free, fault["times"])):
            place(cycle, fault["kind"])
    return plan


class ScenarioPlayer:
    """Stands in for the network: one reading, or one error, per request."""

    def __init__(self, scenario: Dict[str, Any]):
        self.scenario = scenario
        self.name = str(scenario.get("name", "scenario"))
        self._seed = scenario.get("seed", 0)
        self._plans: Dict[str, Dict[int, str]] = {}
        self._values: Dict[str, random.Random] = {}

    def plan_for(self, ammeter_type: str, total_cycles: int) -> Dict[int, str]:
        entry = self.scenario["ammeters"].get(ammeter_type, {})
        plan = build_fault_plan(
            entry.get("faults", []), total_cycles, self._seed, ammeter_type
        )
        self._plans[ammeter_type] = plan
        self._values[ammeter_type] = random.Random(f"{self._seed}:{ammeter_type}:values")
        return plan

    def fault_at(self, ammeter_type: str, cycle: int) -> Optional[str]:
        return self._plans.get(ammeter_type, {}).get(cycle)

    def expectation_for(self, ammeter_type: str) -> Dict[str, Any]:
        return self.scenario["ammeters"].get(ammeter_type, {}).get("expect", {})

    def request(
        self, ammeter_type: str, cycle: int, settings: Mapping[str, Any]
    ) -> float:
        lower, upper = settings["current_range_a"]
        kind = self.fault_at(ammeter_type, cycle)
        if kind == "connection_error":
            raise ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
        if kind == "timeout":
            raise TimeoutError("timed out")
        if kind == "empty_response":
            reply = b""
        elif kind == "invalid_response":
            reply = b"ERROR: simulated device fault"
        elif kind == "out_of_range":
            reply = str(upper * 1.5).encode("utf-8")
        else:
            reply = str(self._values[ammeter_type].uniform(lower, upper)).encode("utf-8")
        return parse_measurement(settings["port"], reply)


def check_expectations(result: Dict[str, Any], expect: Mapping[str, Any]) -> Dict[str, Any]:
    """Compare one ammeter's result with what the scenario expected."""
    actual = {
        "status": result["status"],
        "attempts": result["sampling"]["attempted_count"],
        "passed": result["statistics"]["passed"]["count"],
        "failed": result["statistics"]["failed"]["count"],
        "stopped_early": result["sampling"]["stopped_early"],
    }
    checks = [
        {"name": key, "expected": expect[key], "actual": actual[key],
         "ok": expect[key] == actual[key]}
        for key in EXPECTATION_KEYS
        if key in expect
    ]
    return {"ok": all(check["ok"] for check in checks), "checks": checks}
