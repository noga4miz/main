import threading
from threading import Event
from typing import Dict, Tuple

from Ammeters.Circutor_Ammeter import CircutorAmmeter
from Ammeters.Entes_Ammeter import EntesAmmeter
from Ammeters.Greenlee_Ammeter import GreenleeAmmeter
from Ammeters.client import request_current_from_ammeter


def start_emulators(startup_timeout: float = 5.0) -> Dict[str, Tuple[int, bytes]]:
    ammeters = {
        "greenlee": GreenleeAmmeter(5001),
        "entes": EntesAmmeter(5002),
        "circutor": CircutorAmmeter(5003),
    }
    ready_events = {name: Event() for name in ammeters}

    for name, ammeter in ammeters.items():
        threading.Thread(
            target=ammeter.start_server,
            kwargs={"ready_event": ready_events[name]},
            daemon=True,
        ).start()

    for name, ready_event in ready_events.items():
        if not ready_event.wait(startup_timeout):
            raise TimeoutError(f"{name} ammeter server did not start in time")

    return {
        name: (ammeter.port, ammeter.get_current_command)
        for name, ammeter in ammeters.items()
    }


def main() -> Dict[str, float]:
    ammeters = start_emulators()
    measurements = {}

    for name, (port, command) in ammeters.items():
        current = request_current_from_ammeter(port, command)
        measurements[name] = current
        print(f"{name.title()} measurement: {current:.6f} A")

    return measurements


if __name__ == "__main__":
    main()
