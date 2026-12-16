# Ammeter QA Automation POC

This project uses the supplied Greenlee, ENTES, and CIRCUTOR emulators to run a
shared measurement workflow. It collects configurable samples, calculates
statistics, saves each complete run as JSON, and generates a readable HTML
report with one graph per ammeter.

The readings are randomized emulator output. They are checked for valid numeric
values and configured emulator ranges; they are not evidence of physical
measurement accuracy.

## Requirements

- Python 3.8 or newer is the intended target. The suite was run on Python
  3.14 only; 3.8 was not available to run, so it is untested. The code avoids
  syntax newer than 3.8.
- PyYAML (required) and Plotly (graphs only; installed from `requirements.txt`)

The automation and its tests otherwise use Python's standard library. Pytest,
Allure, a database, and external charting services are not required. Plotly is
embedded in the generated report, so its interactive charts work offline;
without Plotly the report still contains all tables.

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

The runner first runs the automated unit tests, then starts all three emulators, waits for them to be ready, requests the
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

- `count`: set `measurements_count` to an integer of at least 2 and leave
  `total_duration_seconds` as `null`. Leave `sampling_frequency_hz` as `null`
  to sample as fast as the device answers, or set a positive frequency to
  pace the samples (for example 50 readings at 2 Hz takes about 25 seconds).
- `duration`: set `total_duration_seconds` and `sampling_frequency_hz` to
  positive values. Set `measurements_count` to `null`.

The requested sample count is an integer. Current measurements themselves are
numeric amperes and can be decimal values; the assignment does not require
rounding readings to whole amperes.

The current configuration requests 50 attempts per ammeter. The configuration
also holds the device ports, exact emulator commands, and valid current ranges.
Its `testing.error_simulation` section deliberately marks a configurable
number of otherwise in-range readings as failed so the reporting path can
be exercised. It is enabled for three readings per ammeter per run; set
`enabled: false` to disable simulated failures:

```yaml
testing:
  error_simulation:
    enabled: true
    failures_per_ammeter: 3
```

`measurements_count` counts all attempts and is an integer. The simulation also
uses a direct count: `failures_per_ammeter: 3` means three in-range readings
will be marked as simulated failures for each device. If fewer eligible
readings pass, fewer simulated failures can be injected; the actual count is
recorded in JSON and shown in the report.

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
├── logs/<timestamp>_<run-id>.log
└── html/latest.html
```

Every run also writes a log file, `results/logs/<timestamp>_<run-id>.log`
(the name is stored in the run's JSON as `log_file` and shown in the report).
It records the start of the run, each device's sampling plan, every failed
reading with its error type and reason, each simulated failure, the unit-test
summary, each device's outcome, and the final run status. The file includes
`DEBUG` lines with every passed value; the console shows nothing extra. The
logger is `TestLogger` in `src/utils/logger.py`.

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

- Headline counts: readings passed, **real** failures, **simulated** failures,
  and devices passed/failed. A device fails only on real problems (invalid
  reply, out-of-range value, connection error); simulated failures are shown
  but never fail a device or the run's exit code.
- One table with a row per ammeter: status, attempts, passed, failed,
  simulated, and mean, median, standard deviation, minimum and maximum in
  amperes (passed readings only).
- Exactly three interactive graphs, one per ammeter. Passed readings are green
  circles, real failures red crosses and simulated failures amber diamonds.
  A dashed line marks the mean of passed readings, a shaded band one standard
  deviation around it (a narrow band means consistent readings), and a blue
  line the moving average of the last five passed readings. Hover shows cycle,
  time since the start, current in A, outcome and reason. There is no
  forecast line: the data are random, so a projection would mislead.
- A failure-details list per ammeter and, when several runs are selected, a
  run-comparison table (attempts, passed, failed, simulated and the five
  statistics for each run).
- An **Automated tests** section: every unit test with its result, grouped by
  the requirement it proves (including the `main.py` and live-emulator
  tests), plus a headline count. It appears when the run was started with
  `python -m examples.run_tests`, which runs the suite first; use
  `--no-suite` to skip it. A failing test fails the run.
- Errors and the latest run's sampling plan.

Set `analysis.visualization.history_runs_to_compare` in
[`config/config.yaml`](config/config.yaml) to choose how many recent runs to
include: `1` shows only the latest run, and values up to `5` add earlier runs
as thin colored lines in each graph plus rows in the comparison table. Each
graph uses its own vertical scale because the ammeters produce different
current ranges. Values are randomized emulator output and say nothing about
physical accuracy.

The report page is plain HTML (`lang="en"`), so a browser's built-in
translation or a translation extension works on it; run IDs and commands are
marked `translate="no"`. Text inside the graphs is drawn by Plotly and may
not be translated.

Plotly is optional for the report. If it is not installed, the report is
generated with every table and a notice in place of the graphs.

The JSON archive can also be accessed from Python using `save_run`, `load_run`,
`list_runs`, and `load_runs` in `src.testing.result_store`.

### Sample results

[`sample_results/`](sample_results/) holds two real runs (50 readings per
ammeter at 20 Hz, three simulated failures each, each with the 38 unit tests)
and the report that compares them: open [`sample_results/html/latest.html`](sample_results/html/latest.html).
They were produced with:

```sh
python -m examples.run_tests --config config/sample_run.yaml
```

Run it twice to reproduce the two-run comparison. Values differ on every run
because the emulators are random.

JSON archives and the rolling latest HTML report are generated under
`results/`. That directory is intentionally ignored by Git so repeated runs do
not add machine-specific output to the source repository.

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
| Statistics | Known-value mean, median, sample standard deviation, minimum, and maximum test, both on the helper and on a full run; pass/fail groups checked separately | Every reported statistic matches its expected value; sample deviation requires at least two numeric values |
| Saving and retrieving results | JSON round-trip, unique IDs, duplicate protection, and filename/ID validation | Archived run loads back with the same data and is discoverable in history |
| Error handling | Out-of-range reading, connection failure, wrong emulator command, invalid port, and invalid simulated-failure count | Failures are explicit in the result or validation error; the requested sampling plan continues where possible |

Most tests mock device communication so they are repeatable. A
`LiveEmulatorTests` group starts the real emulators on free ports and checks
`main.main()`, sampling all three devices, a wrong command, and an unreachable
port end to end.

## Rebuild or edit a report from saved JSON

`examples/report_tool.py` works on the archive in `results/` (or any folder
given with `--results-dir`). It needs no emulators.

```sh
python -m examples.report_tool list
python -m examples.report_tool render --run latest
python -m examples.report_tool mutate --from latest \
    --fault greenlee:5:timeout --fault entes:10:out_of_range \
    --fault circutor:3:empty_response --value circutor:7:0.05
```

- `render` rebuilds `results/html/latest.html` from a saved run (`--run` takes
  `latest`, a full run ID or a unique prefix).
- `mutate` saves an **edited copy** of a run under a new run ID and renders the
  report from it. The original JSON is never changed. The report labels the
  copy as edited and lists every change; the values are not measured.
- `--fault AMMETER:CYCLE:KIND` turns one reading into a failure. Kinds:
  `timeout`, `connection_error`, `empty_response`, `invalid_response`,
  `out_of_range`, and `simulated` (a valid reading marked failed, like the
  error simulation). Messages match what the client reports for the real
  problem.
- `--value AMMETER:CYCLE:AMPS` replaces a reading, for example to create an
  outlier; a value outside the configured range becomes a failure.
- Counts, statistics, device status and run status are recomputed with the
  same function the framework uses (`finalize_result`), so an edited run is
  judged by the real pass/fail rules.

## Fixes to the supplied code

The assignment asks for errors in the supplied emulation code to be fixed and
explained. These were found by comparing the supplied baseline with its own
README and by running it:

| Problem in the supplied code | Fix |
| --- | --- |
| The supplied README listed ports 5000/5001/5002, but `main.py` started the emulators on 5001/5002/5003. | The configuration uses the real ports (5001, 5002, 5003). |
| The commented-out requests in `main.py` sent `MEASURE_GREENLEE`, `MEASURE_ENTES` and `MEASURE_CIRCUTOR`. The emulators only answer their full commands (`-get_measurement`, `-get_data`, `-get_measurement -current`), so these requests could never work. The README also listed a CIRCUTOR command without `-current`. | The exact commands come from the emulator classes and are in `config.yaml`. `start_emulators` refuses to start if a configured command differs from the emulator's. |
| `main.py` waited a fixed 5 seconds for the servers to start. | Each server signals readiness through an event (`ready_event`), so the runner waits only as long as needed and fails clearly on timeout. |
| Restarting right after a run could fail with "address already in use". | The emulator sets `SO_REUSEADDR` on its socket. |
| An unsupported command received no reply, so a client could wait forever. | The emulator replies `ERROR: unsupported command`; empty requests are ignored. |
| The client printed the response and returned nothing, had no timeout, and accepted any text. | `request_current_from_ammeter` has a 5-second timeout and returns a finite float. Empty, non-numeric and non-finite responses raise explicit errors. |
| `AmmeterTestFramework.run_test` was an empty stub and `config.yaml` had empty values. | Both were implemented (see the sections above). |
| `requirements.txt` listed numpy, scipy, matplotlib, seaborn and pandas, none of which are needed. | Reduced to PyYAML and Plotly. |

## Assumptions and requirement ambiguities

The assignment leaves some points open. Each was resolved the simplest way
that can be checked, and each can be changed in configuration or in one place
in the code.

| Open point | What we assumed | Where to change it |
| --- | --- | --- |
| What is a valid reading? The emulators are random, so no exact value can be expected. | A finite number inside a per-device range derived from the emulator's own formula: Greenlee 0.01-100 A (1-10 V / 0.1-100 ohm), ENTES 5-200 A (0.01-0.1 T x 500-2000), CIRCUTOR 0.001-0.1 A (ten 0.1-1.0 V samples x 1-10 ms). This is our reading of the task, not a stated requirement. | `ammeters.<name>.current_range_a` |
| Are count, duration and frequency alternatives or combinable? | Count (optionally paced by a frequency) or duration with a frequency. Not count together with duration, which would conflict. | `testing.sampling` |
| "Ensure precise timing" has no tolerance. | Samples follow an absolute schedule (no drift); the achieved rate is measured and stored with each result. No pass/fail tolerance is imposed. | `finalize`/sampling in `test_framework.py` |
| When does a device or a run pass? | A device passes with at least two valid readings, no real failure and, in count mode, the full count. A run passes if all devices and the unit tests pass. Deliberately injected faults never fail a device. | `finalize_result` |
| Which readings feed the statistics? | Passed readings only, with the sample standard deviation (n-1). | `_outcome_statistics` |
| How is "comparison of historical results" shown? | A table of every statistic per run plus a graph overlay of up to five runs. | `analysis.visualization.history_runs_to_compare` |
| "Relative accuracy" between ammeter types. | Not claimed. Accuracy needs a trusted reference measurement, which the task does not provide. The report offers consistency instead: the coefficient of variation (standard deviation as a percentage of the mean) per device and run, which is comparable across ammeters of different scale. | not applicable |
| Load or capacity testing. | Not in the specification and not implemented; it would first need an agreed load metric and failure criterion. | see the work plan |
| Supported platforms. | Linux with Python 3.14 was exercised; the code avoids newer syntax and OS-specific calls, but other versions and Windows or macOS were not run. | n/a |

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
The project work plan, including completed phases and deferred optional work,
is in [`ammeter-automation-plan.en.md`](ammeter-automation-plan.en.md).
