"""Problems found in the supplied code, and how each was fixed.

The report lists them on its Findings page, so a reader can see what was
noticed and changed. The baseline is the first commit of this folder
(`chore(qa): add supplied project baseline`); `git diff` against it shows every
change.
"""
from typing import Dict, List

FINDINGS: List[Dict[str, str]] = [
    {
        "id": "F1",
        "severity": "medium",
        "title": "Ports differ between the documentation and the code",
        "where": "main.py, config/config.yaml",
        "problem": "main.py started the emulators on 5001, 5002 and 5003, while the "
        "README (and the commented-out configuration) use 5000, 5001 and 5002.",
        "fix": "The ports follow the README and are set only in config.yaml; main.py "
        "reads them from there.",
    },
    {
        "id": "F2",
        "severity": "high",
        "title": "The commented-out requests could not work",
        "where": "main.py, config/config.yaml, Ammeters/base_ammeter.py",
        "problem": "The requests sent partial commands (for example MEASURE_GREENLEE) to "
        "the wrong ports. The emulator compares the message with the full command "
        "(MEASURE_GREENLEE -get_measurement) for equality; otherwise it sends nothing "
        "and closes the connection, so the client printed 'No data received'. The "
        "commented Circutor command in config.yaml also lacked -current.",
        "fix": "The full commands live in the configuration, and the configuration is "
        "checked against the emulators when the system starts (a wrong command is "
        "rejected with a clear message).",
    },
    {
        "id": "F3",
        "severity": "low",
        "title": "A fixed 5 second wait for the servers to start",
        "where": "main.py, Ammeters/base_ammeter.py",
        "problem": "The code slept 5 seconds and hoped the servers were listening: too "
        "slow when they are ready, and still a race when they are not.",
        "fix": "Each emulator sets a ready event once it listens. The system waits only "
        "as long as needed and fails clearly on a timeout.",
    },
    {
        "id": "F4",
        "severity": "medium",
        "title": "'Address already in use' when running again",
        "where": "Ammeters/base_ammeter.py",
        "problem": "The server socket did not allow reuse of the port, so a second run "
        "right after the first could fail to start.",
        "fix": "The server sets SO_REUSEADDR before binding.",
    },
    {
        "id": "F5",
        "severity": "high",
        "title": "The client had no timeout and returned nothing",
        "where": "Ammeters/client.py",
        "problem": "The client waited forever for a silent device, printed the reply "
        "instead of returning it, and accepted any text as a measurement.",
        "fix": "A timeout, a float return value, and explicit errors for an empty, "
        "non-numeric or non-finite reply.",
    },
    {
        "id": "F6",
        "severity": "high",
        "title": "run_test and config.yaml were empty",
        "where": "src/testing/test_framework.py, config/config.yaml",
        "problem": "run_test was an empty stub, and the configuration had every ammeter "
        "commented out and every sampling value set to NULL.",
        "fix": "Both are implemented: configurable sampling (count or duration, "
        "frequency), per-reading outcomes, error handling and statistics.",
    },
    {
        "id": "F7",
        "severity": "low",
        "title": "requirements.txt listed libraries the code did not use",
        "where": "requirements.txt",
        "problem": "numpy, scipy, matplotlib, seaborn and pandas were listed but not "
        "imported anywhere.",
        "fix": "The framework now uses them: pandas and SciPy (on NumPy) for the "
        "statistics and CSV export, seaborn and matplotlib for the report graphs.",
    },
]
