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
- Installed from `requirements.txt`:
  - PyYAML: configuration
  - pandas, with NumPy underneath: statistics, moving average and CSV export
  - SciPy: coefficient of variation
  - seaborn and matplotlib: the report graphs

Each run also writes its readings to `results/csv/<run_id>.csv`. Pytest,
Allure, a database, and external charting services are not required. The graphs
are PNG images embedded in the report, so it is one self-contained file that
works offline.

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

Install the project's dependencies:

```sh
python -m pip install -r requirements.txt
```

## Run the automation

Run the complete measurement campaign with one command:

```sh
python -m examples.run_tests
```

The runner first runs the automated unit tests, then starts all three
emulators, waits for them to be ready, requests the configured samples, prints
each device's status and statistics, and saves the results, the log and the
report. It exits with a non-zero status if a unit test, startup or a device
fails. Use `--config <file>` for another configuration. The
[configuration tests](#configuration-tests) are part of the run (about 2
minutes); `--no-suite` skips them and the unit tests.

### Scenario runs (simulated results)

```sh
python -m examples.run_tests --scenario config/sample_scenario.json
```

**Why it exists.** The emulators never fail on their own, so a normal run can
only show passing results and the error handling (a timeout, an empty or invalid
reply, a value out of range, a dead device) would never be seen working. The
assignment asks for error simulation and also says to use the supplied
emulators, so the failures are simulated *around* them: a scenario scripts the
failures, the real framework handles them, and the report shows what happened
next to what was expected. A normal run has no simulation, so every failure in
it is a real failure.

A scenario run starts **no emulators**. The results come from a JSON file that
lists, per ammeter, which faults happen in which cycles and what result is
expected. The framework, the error handling and the report run unchanged; only
the network request is replaced by a player that returns a reading or fails the
way the real client does. The supplied emulator code is not touched. The unit
tests are not run (they check the code, not data).

The run passes, and exits with status 0, when every device behaved as the
scenario expects, even though the devices themselves failed on purpose; it
exits with 1 if an expectation was not met. The report is written to
`results/html/latest_scenario.html` with a floating "Scenario run" badge, a
"simulated run" note and, on each ammeter's Overview tab, a **Scenario
expectations** table (only these are highlighted; the rest looks like the
regular report). A finished example is
[`sample_results/html/latest_scenario.html`](sample_results/html/latest_scenario.html).
See the next section for the file format.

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
also holds the device ports, exact emulator commands, valid current ranges, the
client timeout (`testing.request_timeout_seconds`) and a limit on consecutive
failures (`testing.max_consecutive_failures`, default 5; `null` disables it): a
device that fails that many requests in a row is abandoned with a
`DeviceUnresponsive` error instead of stalling the run for minutes.

### Scenario files

```json
{
  "name": "all failure kinds",
  "seed": 7,
  "ammeters": {
    "greenlee": {
      "faults": [{"kind": "timeout", "times": 2},
                 {"kind": "empty_response", "at_cycle": 8},
                 {"kind": "out_of_range", "cycles": [20, 21]}],
      "expect": {"status": "failed", "attempts": 50, "failed": 5}
    },
    "entes": {
      "faults": [{"kind": "connection_error", "from_cycle": 10, "to_cycle": 15}],
      "expect": {"status": "failed", "stopped_early": true}
    },
    "circutor": {"faults": [], "expect": {"status": "passed"}}
  }
}
```

All options (`config/sample_scenario.json` uses every one of them):

| Field | Meaning |
| --- | --- |
| `name`, `description` | free text, shown in the report |
| `seed` | whole number (default 0); makes random choices repeatable |
| `ammeters.<greenlee\|entes\|circutor>` | per device; every part is optional |
| `faults[].kind` | `connection_error`, `timeout`, `empty_response`, `invalid_response`, `out_of_range` |
| `faults[]` placement | exactly one of `times`, `cycles`, `at_cycle`, `from_cycle` + `to_cycle` |
| `expect` | `status` (`passed`/`failed`), `attempts`, `passed`, `failed`, `stopped_early` |

A fault names its cycles with exactly one of `times` (that many random cycles,
repeatable through `seed`), `cycles`, `at_cycle`, or `from_cycle` with
`to_cycle`. `expect` may contain `status`, `attempts`, `passed`, `failed` and
`stopped_early`. Readings without a fault are random values inside the
configured range, repeatable through the seed. Fault kinds and the error the
client reports for each:

| Kind | What the device does | Error recorded |
| --- | --- | --- |
| `connection_error` | is switched off | `ConnectionRefusedError` |
| `timeout` | does not answer in time | `TimeoutError` |
| `empty_response` | closes the connection without data | `ConnectionError` (no data) |
| `invalid_response` | answers with text, not a number | `ValueError` (invalid measurement) |
| `out_of_range` | answers with a value above the range | `ValueError` (outside the range) |

A normal run (`python -m examples.run_tests`) has no simulation: every failure
in it is a real failure and fails the device. Scenario runs are saved in the
same `results/json` folder, marked with a `scenario` field, and are never mixed
into the comparison of real runs.

`measurements_count` counts all attempts, including failed ones.

| Ammeter | Port | Command |
| --- | ---: | --- |
| Greenlee | 5000 | `MEASURE_GREENLEE -get_measurement` |
| ENTES | 5001 | `MEASURE_ENTES -get_data` |
| CIRCUTOR | 5002 | `MEASURE_CIRCUTOR -get_measurement -current` |

Configuration is validated before use. Conflicting sampling modes, missing
device settings, invalid ports, and invalid ranges are reported as errors.

## Results and reports

Each successful or failed campaign is archived as one JSON file containing the
run ID, timestamps, configuration snapshot, and results for all three devices.
The HTML report is a single `latest.html` file that is replaced after every
run (a scenario run writes `latest_scenario.html` instead):

```text
results/
├── json/<run-id>.json
├── logs/<timestamp>_<run-id>.log
├── csv/<run-id>.csv
└── html/latest.html
```

Every run also writes a log file, `results/logs/<timestamp>_<run-id>.log`
(the name is stored in the run's JSON as `log_file` and shown in the report).
It records the start of the run, each device's sampling plan, every failed
reading with its error type and reason, each scripted fault, the unit-test
summary, each device's outcome, and the final run status. The file includes
`DEBUG` lines with every passed value; the console shows nothing extra. The
logger is `TestLogger` in `src/utils/logger.py`.

Open `results/html/latest.html` to review the latest run and its charts. Older
run data remains in the JSON archive; the HTML report itself is not duplicated
for every run.

Each JSON measurement records its cycle, value, pass/fail outcome, sample
time, any error and, in a scenario run, the scripted `scenario_fault`. The
`statistics` object has separate `passed` and `failed` groups, each with a
count and descriptive statistics for available numeric values. A request error
without a numeric reading contributes to the failed count but not to numeric
statistics. Each device also records `sampling.stopped_early`, and in a
scenario run an `expectation` with each check.

The report is laid out like an Allure report: a sidebar with five pages, and
the page draws itself from the run's data embedded in the file (open it in a
browser; it needs JavaScript).

- **Overview**: the run's status, donuts of test cases and readings (click a part
  to open those tests in Suites), a bar per suite, the ammeters ranked by
  consistency (lowest CV first, precision not accuracy), the failed test cases and the
  environment (run ID, times, duration, sampling plan, ports and ranges, log
  file, a link to the run's JSON).
- **Suites**: a tree on the left and the selected test on the right. By default
  tests are grouped **by ammeter**: Greenlee, Entes and Circutor each hold their
  *measurement run* and the unit tests that exercise that ammeter (a test that
  loops over the ammeters appears under each, with that ammeter's own result);
  tests that are not ammeter-specific are under *General*. The group selector
  can also group by requirement. The tree has a search box and status filters.
  A unit test shows its requirement, description, failure message and method.
  An ammeter's page has tabs: **Overview** (status of the measurement run,
  scenario expectations, the sampling parameters, and a table that compares all
  configuration tests of that ammeter; without them, the statistics and graph of
  the measurement run), **Execution** (every reading as a step), **Logs** (the
  run-log lines that name that ammeter, without per-reading DEBUG lines) and
  **History** (the statistics of the measurement run next to earlier runs).
- **Reliability ranking** (on the Overview): the ammeters ordered by the share
  of passed readings in this run, equal shares by the lower CV. It is not
  accuracy.
- **CSV**: every test that measured has a **Download CSV** link with its own
  readings (the file is inside the report). `results/csv/<run_id>.csv` holds all
  readings of the run, with a `test` column.
- **Run log**: the key lines of the run's log file (everything except the
  per-reading DEBUG lines). Log times are UTC, like the report.
- **Findings**: the fixes to the supplied code (see "Fixes to the supplied code"
  below), so a reader of the report sees what was changed.

The graph of each measurement run (set `analysis.visualization.enabled: false` for
none) is an image that marks passed readings with green circles and failures with red crosses; a
dashed line is the mean of passed readings, a shaded band one standard deviation
around it, a blue line the moving average of the last five passed readings, and
earlier runs are thin colored lines. A box plot beside it shows the spread of
the passed readings. Time, outcome and reason of each reading are in
**Execution**. A request that got no usable reply has no value; it is a thin
red cross at the bottom edge. There is no forecast line: the data are random.

The statistics are those listed in `analysis.statistical_metrics`, in amperes,
with four significant digits. A CV above 100 % is flagged "high variation" for
attention; it never changes pass/fail. The unit tests appear when the run was
started with `python -m examples.run_tests` (it runs the suite first;
`--no-suite` skips it); a failing test fails the run. In a scenario run there is
a floating "Scenario run" badge, a "simulated run" note, and each measurement
shows the scenario's expectations.

Which tests belong to which ammeter comes from the suite runner: tests that
loop with `subTest(ammeter=...)` are detected automatically, and
`TEST_DEVICES` in [`src/testing/suite_runner.py`](src/testing/suite_runner.py)
lists the few others. A test that merely uses one ammeter as an example stays
under *General*.

The report's CSS, page script and templates are in
[`src/testing/report_assets/`](src/testing/report_assets/); they are inlined, so
each report is one file.

The report is in English. Browsers can translate it ("Translate page"): it
declares `lang="en"` and marks code, logs and charts `translate="no"`. Setting
`analysis.translation_widget: true` also adds a language picker (Google Website
Translator) to the report; it needs internet and sends the page text to Google
when a language is chosen, so it is off by default.

Set `analysis.visualization.history_runs_to_compare` in
[`config/config.yaml`](config/config.yaml) to choose how many recent runs to
include: `1` shows only the latest run, and values up to `5` add earlier runs
as thin colored lines in each graph plus rows in the comparison table. Each
graph uses its own vertical scale because the ammeters produce different
current ranges. Values are randomized emulator output and say nothing about
physical accuracy.

Text inside the graphs is part of the image and is not translated.

The JSON archive can also be accessed from Python using `save_run`, `load_run`,
`list_runs`, and `load_runs` in `src.testing.result_store`.

### Sample results

[`sample_results/`](sample_results/) holds two real runs (50 readings per
ammeter at 20 Hz, each with the unit tests and a log file) and the report that
compares them: open [`sample_results/html/latest.html`](sample_results/html/latest.html).
The readings are also there as CSV, in `sample_results/csv/`.
A third, scripted run (`config/sample_scenario.json`) has its own report,
[`sample_results/html/latest_scenario.html`](sample_results/html/latest_scenario.html).
They were produced with:

```sh
python -m examples.run_tests --config config/sample_run.yaml
python -m examples.run_tests --config config/sample_run.yaml --scenario config/sample_scenario.json
```

Run the first command twice to reproduce the two-run comparison. Values differ on every run
because the emulators are random.

JSON archives, logs and the rolling latest HTML report are generated under
`results/`. That directory is intentionally ignored by Git so repeated runs do
not add machine-specific output to the source repository.

## Configuration tests

A normal run shows that the framework works with one configuration (the sanity
run). [`config_tests/test_matrix.py`](config_tests/test_matrix.py) holds one test
per configuration; each runs the real emulators and checks status, number of
readings, run time, sampling rate and early stop. Invalid configurations must be
refused.

```sh
python -m examples.run_tests                    # in the run report, about 2.5 minutes
python -m examples.run_tests --no-suite         # skip them, and the unit tests
python -m unittest config_tests.test_matrix     # them alone, no report
python -m unittest config_tests.test_matrix -k duration
```

In the report, **Suites** lists each test under each ammeter, next to its summary
page and unit tests, with its configuration, checks and its own graph (current
over time, and the gap between readings). To add a test, add a method that calls
`run_config` with the settings and the expected result. The supplied emulators
draw their own voltage at random, so no test can set it.

## Run the automated checks

The checks use `unittest` and need no setup; the live-emulator tests start the
emulators themselves on free ports:

```sh
python -m unittest discover -s tests -v
```

The tests are split by topic in [`tests/`](tests/): `test_configuration.py`,
`test_measurement.py`, `test_live_emulators.py`, `test_scenario.py`,
`test_results_and_report.py`, `test_logging.py` and `test_suite_reporting.py`.
`tests/support.py` holds the helpers they share. To run one file:
`python -m unittest discover -s tests -p "test_measurement.py" -v`.

### Requirement-to-test coverage

Every test is mapped to a requirement in `src/testing/suite_runner.py`, and the
report's **Suites** page shows each test's requirement with its result. A test
keeps the mapping complete: a new test without an entry fails.

| What is checked | Test coverage | Success condition |
| --- | --- | --- |
| `main.py` returns data | `LiveEmulatorTests` runs `main.main()` on real emulators | A finite reading in range per ammeter |
| Measurement request, all three devices | Mocked requests per device, client parsing, and live sampling of all three | Configured port/command is used; numeric responses parse; empty/error responses and connection failures are explicit |
| Configured sampling | Count mode, count with frequency, duration mode, with a fake clock for timing | The configured number of attempts is recorded; samples follow the configured schedule |
| Statistics | Known-value mean, median, sample standard deviation, minimum, maximum and coefficient of variation, on the helper and on a full run | Every statistic matches its expected value |
| Saving, retrieving and comparing results | JSON round trip, unique IDs, duplicate protection, filename/ID validation, `load_runs`, comparison table and overlay | Archived run loads back unchanged and is discoverable |
| Error handling | Out-of-range, connection failure, wrong command, unreachable port, consecutive-failure limit, invalid configuration | Failures are explicit; sampling continues where possible; an unresponsive device stops early |
| Scenario runs | Fault placement (explicit and seeded random), file validation, every fault kind through the framework, expectations, no emulators started, separate report, kept out of real-run comparison | Each fault is recorded as the real client reports it; a run passes only if expectations are met |
| Server misbehaviour | A test-only emulator subclass that closes the connection, sends text, sends an out-of-range number or stays silent | The real client reports each as its own error and the device keeps answering afterwards |
| Logging | Log file content per level, per-run isolation, runner log name | Failures and run status are in the log |
| Consistency ranking | CV per ammeter, ordering on the Overview page | Ammeters are ranked lowest CV first |
| Report | Failures with reasons, configured columns and graphs, self-contained file, test results section, scenario report | The report states what happened |

Most tests mock device communication so they are repeatable. A
`LiveEmulatorTests` group and a `ServerFaultTests` group use real servers end
to end.

## Rebuild a report from saved JSON

`src/testing/html_report.py` works on the archive in `results/` (or any folder
given with `--results-dir`). It needs no emulators.

```sh
python -m src.testing.html_report --list
python -m src.testing.html_report --run latest
```

`--run` rebuilds the report from a saved run (it takes `latest`, a full
run ID or a unique prefix); a scenario run is written to `latest_scenario.html`.

## Fixes to the supplied code

The assignment asks for errors in the supplied emulation code to be fixed and
explained. These were found by comparing the supplied baseline with its own
README and by running it. The emulator classes are otherwise unchanged. The
first commit of this folder is the untouched baseline, so `git diff` shows each
change, and the report lists the same fixes on its **Findings** page (from
[`src/testing/findings.py`](src/testing/findings.py)):

| Problem in the supplied code | Fix |
| --- | --- |
| The supplied README (and the commented ports in `config.yaml`) list 5000/5001/5002, but `main.py` hard-coded 5001/5002/5003. | The ports follow the README: 5000, 5001, 5002. They are set only in `config.yaml`, and `main.py` starts each emulator on its configured port. On macOS, port 5000 may be taken by AirPlay Receiver; change it in `config.yaml` if so. |
| The commented-out requests in `main.py` sent `MEASURE_GREENLEE`, `MEASURE_ENTES` and `MEASURE_CIRCUTOR`. The emulators only answer their full commands (`-get_measurement`, `-get_data`, `-get_measurement -current`), so these requests could never work. The README also listed a CIRCUTOR command without `-current`. | The exact commands come from the emulator classes and are in `config.yaml`. `start_emulators` refuses to start if a configured command differs from the emulator's. |
| `main.py` waited a fixed 5 seconds for the servers to start. | Each server signals readiness through an event (`ready_event`), so the runner waits only as long as needed and fails clearly on timeout. |
| Restarting right after a run could fail with "address already in use". | The emulator sets `SO_REUSEADDR` on its socket. |
| The client printed the response and returned nothing, had no timeout, and accepted any text. | `request_current_from_ammeter` has a configurable timeout (default 5 seconds) and returns a finite float. Empty, non-numeric and non-finite responses raise explicit errors. |
| `AmmeterTestFramework.run_test` was an empty stub and `config.yaml` had empty values. | Both were implemented (see the sections above). |
| `requirements.txt` listed numpy, scipy, matplotlib, seaborn and pandas, but nothing imported them. | They are now used for statistics, CSV export and static charts. |

## Assumptions and requirement ambiguities

The assignment leaves some points open. Each was resolved the simplest way
that can be checked, and each can be changed in configuration or in one place
in the code.

| Open point | What we assumed | Where to change it |
| --- | --- | --- |
| What is a valid reading? The emulators are random, so no exact value can be expected. | A finite number inside a per-device range derived from the emulator's own formula: Greenlee 0.01-100 A (1-10 V / 0.1-100 ohm), ENTES 5-200 A (0.01-0.1 T x 500-2000), CIRCUTOR 0.001-0.1 A (ten 0.1-1.0 V samples x 1-10 ms). This is our reading of the task, not a stated requirement. | `ammeters.<name>.current_range_a` |
| Are count, duration and frequency alternatives or combinable? | Count (optionally paced by a frequency) or duration with a frequency. Not count together with duration, which would conflict. | `testing.sampling` |
| "Ensure precise timing" has no tolerance. | Samples follow an absolute schedule (no drift); the achieved rate is measured and stored with each result. No pass/fail tolerance is imposed. | `AmmeterTestFramework.run_test` |
| When does a device or a run pass? | A device passes with at least two valid readings, no real failure and, in count mode, the full count. A run passes if all devices and the unit tests pass. | `finalize_result` |
| Which readings feed the statistics? | Passed readings only, with the sample standard deviation (n-1). | `outcome_statistics` |
| How is "comparison of historical results" shown? | A table of every statistic per run plus a graph overlay of up to five runs. | `analysis.visualization.history_runs_to_compare` |
| "Relative accuracy" and "most reliable" method between ammeter types. | Accuracy is not claimed: it needs a trusted reference measurement, which the task does not provide. The report quantifies **precision** instead: the coefficient of variation (standard deviation as a percentage of the mean) per device and run, comparable across ammeters of different scale, and ranks the ammeters by it on the Overview page (lowest first). The ranking says which ammeter is the most consistent, not which one is correct. | not applicable |
| Load or capacity testing. | Not in the specification and not implemented; it would first need an agreed load metric and failure criterion. | see the work plan |
| Supported platforms. | Linux with Python 3.14 was exercised; the code avoids newer syntax and OS-specific calls, but other versions and Windows or macOS were not run. | n/a |

## Design decisions and scope

- The supplied `AmmeterTestFramework` is completed and reused; this project
  does not replace it with pytest.
- Randomized readings are checked against numeric validity and configured
  emulator bounds, not against exact expected values. Failures are simulated
  outside the product, by scenario runs, so the supplied emulators stay as
  supplied.
- Standard deviation is the sample standard deviation and requires at least two
  measurements.
- JSON is the POC archive: one file per run, with all three ammeters. A
  database is not justified for the current scope.
- seaborn and matplotlib draw the graphs as images embedded in the one
  HTML file. They are not interactive: exact values are in the report tables.
- The emulator startup and client flow were aligned with the supplied emulator
  ports and commands. The client now reports invalid or empty measurement
  responses explicitly.
- Physical accuracy assessment and load-capacity searches remain optional
  future work. Accuracy requires a trusted reference; capacity testing first
  needs an agreed metric and pass/fail criteria. Consistency is reported as
  the coefficient of variation.

The original task requirements are in
[`Exam/ammeter-test-specification.md`](Exam/ammeter-test-specification.md).
The project work plan, including completed phases and deferred optional work,
is in [`ammeter-automation-plan.en.md`](ammeter-automation-plan.en.md).
