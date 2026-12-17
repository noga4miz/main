import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

from Ammeters.Circutor_Ammeter import CircutorAmmeter
from Ammeters.Entes_Ammeter import EntesAmmeter
from Ammeters.Greenlee_Ammeter import GreenleeAmmeter
from Ammeters.base_ammeter import AmmeterEmulatorBase
from Ammeters.client import request_current_from_ammeter
from src.utils.config import load_config, validate_config


AMMETER_CLASSES = {
    "greenlee": GreenleeAmmeter,
    "entes": EntesAmmeter,
    "circutor": CircutorAmmeter,
}


def start_emulator_fleet(
    config: Optional[Dict[str, Any]] = None,
    startup_timeout: float = 5.0,
) -> Dict[str, AmmeterEmulatorBase]:
    """Start the three emulators and return them, so a test can control them."""
    if config is None:
        config = load_config()
    else:
        validate_config(config)
    ammeters = {}
    for name, ammeter_class in AMMETER_CLASSES.items():
        settings = config["ammeters"][name]
        ammeter = ammeter_class(settings["port"])
        configured_command = settings["command"].encode("utf-8")
        if configured_command != ammeter.get_current_command:
            raise ValueError(
                f"Configured command for {name} does not match its emulator"
            )
        ammeters[name] = ammeter

    for name, ammeter in ammeters.items():
        ready = threading.Event()
        threading.Thread(
            target=ammeter.start_server,
            kwargs={"ready_event": ready},
            daemon=True,
        ).start()
        if not ready.wait(startup_timeout):
            raise TimeoutError(f"{name} ammeter server did not start in time")
    return ammeters


def start_emulators(
    config: Optional[Dict[str, Any]] = None,
    startup_timeout: float = 5.0,
) -> Dict[str, Tuple[int, bytes]]:
    if config is None:
        config = load_config()
    ammeters = start_emulator_fleet(config, startup_timeout)
    return {
        name: (
            ammeter.port,
            config["ammeters"][name]["command"].encode("utf-8"),
        )
        for name, ammeter in ammeters.items()
    }


def main(config_path: Optional[Union[str, Path]] = None) -> Dict[str, float]:
    config = load_config(config_path)
    ammeters = start_emulators(config)
    measurements = {}

    for name, (port, command) in ammeters.items():
        current = request_current_from_ammeter(port, command)
        measurements[name] = current
        print(f"{name.title()} measurement: {current:.6f} A")

    return measurements


if __name__ == "__main__":
    main()
