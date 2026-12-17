"""The faults a measurement request can run into.

Each kind is what the client sees when the device misbehaves. A scenario run
(`scenario.py`) replays them without any emulator.
"""

FAULT_KINDS = {
    "connection_error": "the device is switched off (connection refused)",
    "timeout": "the device does not answer in time",
    "empty_response": "the device closes the connection without data",
    "invalid_response": "a reply that is not a number",
    "out_of_range": "a number outside the configured current range",
}
