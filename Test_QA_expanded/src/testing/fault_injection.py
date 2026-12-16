"""Plan and apply faults by controlling the real emulators during a run.

A plan maps a measurement cycle to a fault kind. Before that cycle the
controller switches the emulator off or makes it misbehave, the framework makes
its normal request (so the real error handling runs), and the controller then
restores the device. The failure is therefore genuine; only its cause is
deliberate, and the reading is labelled with `injected_fault`.
"""
import random
from typing import Any, Dict, Mapping, Optional, Sequence

from .faults import FAULT_KINDS


def build_fault_plan(
    simulation: Mapping[str, Any],
    ammeter_type: str,
    total_cycles: int,
    seed: Optional[int],
) -> Dict[int, str]:
    """Return {cycle: fault kind} for one ammeter.

    Explicit `scenarios` come first. `failures_per_ammeter` more cycles are
    then picked at random (seeded, so a recorded seed reproduces the plan),
    always leaving at least two cycles without a fault.
    """
    plan: Dict[int, str] = {}
    for scenario in simulation.get("scenarios") or []:
        if scenario["ammeter"] != ammeter_type:
            continue
        first = scenario.get("at_cycle", scenario.get("from_cycle"))
        last = scenario.get("at_cycle", scenario.get("to_cycle"))
        for cycle in range(first, min(last, total_cycles) + 1):
            plan[cycle] = scenario["fault"]

    wanted = simulation.get("failures_per_ammeter", 0)
    rng = random.Random(f"{seed}:{ammeter_type}")
    kinds: Sequence[str] = simulation.get("fault_kinds") or list(FAULT_KINDS)
    free_cycles = [cycle for cycle in range(1, total_cycles + 1) if cycle not in plan]
    spare = max(0, total_cycles - len(plan) - 2)
    for cycle in sorted(rng.sample(free_cycles, min(wanted, spare, len(free_cycles)))):
        plan[cycle] = rng.choice(list(kinds))
    return plan


class FaultController:
    """Turns real emulators off or makes them misbehave, then restores them."""

    def __init__(
        self,
        emulators: Mapping[str, Any],
        request_timeout: float,
        current_ranges: Mapping[str, Sequence[float]],
    ):
        self._emulators = emulators
        self._timeout = request_timeout
        self._ranges = current_ranges

    def apply(self, ammeter_type: str, kind: str) -> None:
        emulator = self._emulators[ammeter_type]
        if kind == "connection_error":
            emulator.stop()
        elif kind == "timeout":
            emulator.slow_seconds = self._timeout + 1.0
            emulator.set_fault("timeout")
        elif kind == "out_of_range":
            emulator.set_fault("out_of_range", self._ranges[ammeter_type][1] * 1.5)
        else:
            emulator.set_fault(kind)

    def clear(self, ammeter_type: str) -> None:
        emulator = self._emulators[ammeter_type]
        emulator.clear_fault()
        if not emulator.is_running:
            emulator.start()
