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
- PyYAML and Plotly (installed from `requirements.txt`)

The automation and its tests otherwise use Python's standard library. Pytest,
Allure, a database, and external charting services are not required. Plotly is
embedded in the generated report, so its interactive charts work offline.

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
run ID, timestamps, configuration snapshot, and results for all three devices.
The HTML dashboard is a single `latest.html` file that is replaced after every
run:

```text
results/
├── json/<run-id>.json
└── html/latest.html
```

Open `results/html/latest.html` to review the latest run and its charts. Older
run data remains in the JSON archive; the HTML report itself is not duplicated
for every run.

The run report shows:

- Overall and per-device pass/fail status and sample counts.
- A compact comparison of each device's mean and sample standard deviation.
- Exactly three interactive graphs: one per ammeter. Each colored line shows
  that ammeter's readings over all measurement cycles in one run.
- A legend with each run's start date and run ID; hover to inspect cycle values.
- All five required statistics and plain-language explanations.
- Errors and the latest run's sampling plan.

Set `analysis.visualization.history_runs_to_compare` in
[`config/config.yaml`](config/config.yaml) to choose how many recent runs to
overlay: `1` shows only the latest run by default, and values up to `5` add
older runs as differently colored lines. The setting is capped at five runs.
Each graph uses its own vertical scale because the ammeters produce different
current ranges. Since emulator values are randomized, the lines can fluctuate
and should not be read as a physical-accuracy trend.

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
- Plotly generates the three interactive graphs in one self-contained HTML
  dashboard. The report does not load chart code from a network service.
- The emulator startup and client flow were aligned with the supplied emulator
  ports and commands. The client now reports invalid or empty measurement
  responses explicitly.
- Physical accuracy assessment, error simulation, advanced visualization,
  performance-consistency studies, and load-capacity searches are optional
  future work. Accuracy requires a trusted reference; capacity testing first
  needs an agreed metric and pass/fail criteria.

The original task requirements are in
[`Exam/ammeter-test-specification.md`](Exam/ammeter-test-specification.md).
