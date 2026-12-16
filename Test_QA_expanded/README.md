# Ammeter QA Automation POC

This project uses the supplied Greenlee, ENTES, and CIRCUTOR emulators to run a
shared measurement workflow. It collects configurable samples, calculates
statistics, saves each complete run as JSON, and generates a readable HTML
report with one graph per ammeter.

The readings are randomized emulator output. They are checked for valid numeric
values and configured emulator ranges; they are not evidence of physical
measurement accuracy.

## Requirements

- Python 3.8 or newer
- PyYAML (installed from `requirements.txt`)

The automation and its tests use Python's standard library. Pytest, Allure, a
database, and external charting services are not required.

## Setup

From the `Test_QA_expanded` directory:

```sh
python3 -m venv .venv
```

Activate the environment:

```sh
# Linux or macOS
source .venv/bin/activate

# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

Install the project's dependency:

```sh
python -m pip install -r requirements.txt
```

## Run the automation

Run the complete measurement campaign with one command:

```sh
python -m examples.run_tests
```

The runner starts all three emulators, waits for them to be ready, requests the
configured samples, prints each device's status and statistics, and saves the
results. It exits with a non-zero status if startup or a device test fails.

To request and print one reading from each emulator without running the
statistical test workflow:

```sh
python main.py
```

The `main()` function in `main.py` also returns a mapping of ammeter names to
numeric readings when called from Python.

## Configure sampling and devices

Edit [`config/config.yaml`](config/config.yaml). Sampling has two explicit
modes:

- `count`: set `measurements_count` to an integer of at least 2. Set duration
  and frequency to `null`.
- `duration`: set `total_duration_seconds` and `sampling_frequency_hz` to
  positive values. Set `measurements_count` to `null`.

The default is three readings per ammeter. The configuration also holds the
device ports, exact emulator commands, and valid current ranges:

| Ammeter | Port | Command |
| --- | ---: | --- |
| Greenlee | 5001 | `MEASURE_GREENLEE -get_measurement` |
| ENTES | 5002 | `MEASURE_ENTES -get_data` |
| CIRCUTOR | 5003 | `MEASURE_CIRCUTOR -get_measurement -current` |

Configuration is validated before use. Conflicting sampling modes, missing
device settings, invalid ports, and invalid ranges are reported as errors.

## Results and reports

Each successful or failed campaign is archived as one JSON file containing the
run ID, timestamps, configuration snapshot, and results for all three devices:

```text
results/
├── json/<run-id>.json
└── html/
    ├── <run-id>.html
    └── history.html
```

Open the run's HTML file in a browser to see:

- Overall and per-device pass/fail status and sample counts.
- A compact comparison of each device's mean and sample standard deviation.
- A separate current-versus-sample graph for each ammeter, with the mean shown.
- All five required statistics and plain-language explanations.
- Errors and links to the historical run comparison.

The history page lists previous run IDs and compares mean and standard
deviation. Each chart has its own vertical scale because the emulators produce
different current ranges. A lower standard deviation describes less variation
in that run; it does not prove better accuracy.

The JSON archive can also be accessed from Python using `save_run`, `load_run`,
`list_runs`, and `load_runs` in `src.testing.result_store`.

### Example output

An observed three-reading emulator run produced the following summary (new runs
will differ because the emulators generate randomized values):

| Ammeter | Status | Readings | Mean (A) | Sample standard deviation (A) |
| --- | --- | ---: | ---: | ---: |
| Greenlee | Passed | 3 | 0.073188 | 0.051794 |
| ENTES | Passed | 3 | 44.200935 | 10.040494 |
| CIRCUTOR | Passed | 3 | 0.035404 | 0.007498 |

The complete JSON and HTML for every local run are generated under `results/`.
That directory is intentionally ignored by Git so repeated runs do not add
machine-specific output to the source repository.

## Run the automated checks

The focused checks use `unittest` and do not require live emulator servers:

```sh
python -m unittest discover -s tests -v
```

They cover configuration validation, both sampling modes, statistics and
measurement bounds, JSON persistence, HTML content, and the complete runner's
archive/report workflow.

## Design decisions and scope

- The supplied `AmmeterTestFramework` is completed and reused; this project
  does not replace it with pytest.
- Randomized readings are checked against numeric validity and configured
  emulator bounds, not against exact expected values.
- Standard deviation is the sample standard deviation and requires at least two
  measurements.
- JSON is the POC archive: one file per run, with all three ammeters. A
  database is not justified for the current scope.
- HTML and SVG are generated locally without a charting library or a network
  dependency.
- The emulator startup and client flow were aligned with the supplied emulator
  ports and commands. The client now reports invalid or empty measurement
  responses explicitly.
- Physical accuracy assessment, error simulation, advanced visualization,
  performance-consistency studies, and load-capacity searches are optional
  future work. Accuracy requires a trusted reference; capacity testing first
  needs an agreed metric and pass/fail criteria.

The original task requirements are in
[`Exam/ammeter-test-specification.md`](Exam/ammeter-test-specification.md).
