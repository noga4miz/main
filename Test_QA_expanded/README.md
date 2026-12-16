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

The requested sample count is an integer. Current measurements themselves are
numeric amperes and can be decimal values; the assignment does not require
rounding readings to whole amperes.

The current configuration requests 50 attempts per ammeter. The configuration
also holds the device ports, exact emulator commands, and valid current ranges.
Its `testing.error_simulation` section deliberately marks a configurable
percentage of otherwise in-range readings as failed so the reporting path can
be exercised. It is enabled at 5% for this demo; set `enabled: false` to
disable simulated failures:

```yaml
testing:
  error_simulation:
    enabled: true
    failure_percentage: 5
```

`measurements_count` is an integer because it counts attempts. `failure_percentage`
is also configured as a whole number from `0` to `100` because it is a
percentage; for example, `5` means a 5% chance, not 5 failed readings out of
50. The number of simulated failures in a run is random and is not guaranteed
to equal exactly 5% of attempts.

The simulation does not alter the numeric reading. It marks that attempt as a
simulated failure, records the reason, and continues the rest of the sampling
plan. Real out-of-range readings and request errors are also recorded as
failures.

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

Each JSON measurement now records its cycle, value, pass/fail outcome, sample
time, and any error. The `statistics` object has separate `passed` and `failed`
groups, each with a count and descriptive statistics for available numeric
values. A request error without a numeric reading contributes to the failed
count but not to numeric statistics. Older JSON archives remain readable and
are treated as having passed numeric readings because they predate per-sample
outcomes.

The run report shows:

- Passed/failed measurement totals and passed/failed device totals at the top.
- Exactly three interactive graphs: one per ammeter, with passed points in
  green and failed points in red.
- A linear trend line based on passed points from the latest run, plus a
  dashed projection over the next 10 cycles. Both are explicitly illustrative:
  the emulators generate random values, so the projection is not a prediction.
- Run dates and IDs in the legend; hover to inspect individual cycle values.
- Separate statistics for passed and failed numeric readings, plus failure
  details for attempts without a valid numeric point.
- Errors and the latest run's sampling plan.

Set `analysis.visualization.history_runs_to_compare` in
[`config/config.yaml`](config/config.yaml) to choose how many recent runs to
overlay: `1` shows only the latest run by default, and values up to `5` add
older runs. Passed/failed colors stay consistent across runs; the legend labels
each run by date and ID. The setting is capped at five runs.
Each graph uses its own vertical scale because the ammeters produce different
current ranges. Since emulator values are randomized, the lines can fluctuate
and should not be read as a physical-accuracy trend.

The JSON archive can also be accessed from Python using `save_run`, `load_run`,
`list_runs`, and `load_runs` in `src.testing.result_store`.

The complete JSON and HTML for every local run are generated under `results/`.
That directory is intentionally ignored by Git so repeated runs do not add
machine-specific output to the source repository.

## Run the automated checks

The focused checks use `unittest` and do not require live emulator servers:

```sh
python -m unittest discover -s tests -v
```

### Requirement-to-test coverage

| What is checked | Test coverage | Success condition |
| --- | --- | --- |
| Measurement request and connection | Mocked valid request for each of Greenlee, ENTES, and CIRCUTOR; client parsing test; unavailable-device test for all three | Configured port/command is used; numeric responses parse; empty/error responses and connection failures are explicit |
| Configured number of samples | Count-mode test for all three devices; failed samples are also tested | Exactly the configured number of attempts is recorded, including failed attempts |
| Sampling timing | Deterministic duration/frequency test and duration-mode integration test | Samples follow the configured interval and the run covers the configured duration |
| Statistics | Known-value mean, median, sample standard deviation, minimum, and maximum test; pass/fail groups checked separately | Every reported statistic matches its expected value; sample deviation requires at least two numeric values |
| Saving and retrieving results | JSON round-trip, unique IDs, duplicate protection, and filename/ID validation | Archived run loads back with the same data and is discoverable in history |
| Error handling | Out-of-range reading, connection failure, wrong emulator command, invalid port, and invalid error-simulation percentage | Failures are explicit in the result or validation error; the requested sampling plan continues where possible |

These are automated unit tests; device communication is mocked in the
per-device cases so the suite is repeatable and does not depend on ports being
free. A separate live emulator campaign was also run manually.

## Design decisions and scope

- The supplied `AmmeterTestFramework` is completed and reused; this project
  does not replace it with pytest.
- Randomized readings are checked against numeric validity and configured
  emulator bounds, not against exact expected values. Simulated failures are
  clearly distinguished from actual invalid responses.
- Standard deviation is the sample standard deviation and requires at least two
  measurements.
- JSON is the POC archive: one file per run, with all three ammeters. A
  database is not justified for the current scope.
- Plotly generates the three interactive graphs in one self-contained HTML
  dashboard. The report does not load chart code from a network service.
- The emulator startup and client flow were aligned with the supplied emulator
  ports and commands. The client now reports invalid or empty measurement
  responses explicitly.
- Physical accuracy assessment, performance-consistency studies, and
  load-capacity searches remain optional future work. Accuracy requires a
  trusted reference; capacity testing first needs an agreed metric and
  pass/fail criteria.

The original task requirements are in
[`Exam/ammeter-test-specification.md`](Exam/ammeter-test-specification.md).
