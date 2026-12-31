# Ammeter Automation POC: Work Plan

## Purpose and source requirements

Complete the supplied ammeter-emulator project as a proof of concept (POC).
The automation runs a common measurement workflow against Greenlee, ENTES, and
CIRCUTOR, analyzes the readings, archives each run as JSON, and creates a
readable HTML report.

The original assignment is documented in
[`Exam/ammeter-test-specification.md`](Exam/ammeter-test-specification.md).
The implementation-to-requirement and test mapping is in the
[README](README.md#requirement-to-test-coverage).

## Delivery status

The core workflow runs, but an independent review (2026-12-16) found gaps
against the explicit assignment requirements. Earlier versions of this plan
said no mandatory work remained; that was incorrect. The tracker below is the
source of truth and is updated after each task.

### Requirement tracker (source: `Exam/ammeter-test-specification.md`)

Legend: Done / Partial / Open. "Proof" means an automated test or a recorded
manual check.

| # | Explicit requirement (spec line) | Status | Gap and planned task |
| --- | --- | --- | --- |
| R1 | `main.py` works and returns data (L9-10) | Done | `LiveEmulatorTests` calls `main.main()` against real emulators. |
| R2 | Document installed libraries (L11) | Done | README and `requirements.txt`. |
| R3 | Unified API for three ammeters, consistent results (L63-66) | Done | Mocked per-device tests plus live emulator tests. |
| R4 | Configurable count, duration and frequency, precise timing (L68-73) | Done | Count mode accepts an optional frequency; duration mode uses duration plus frequency. Timing is tested with a fake clock and was measured live at 4.999 Hz for 5 Hz. |
| R5 | Mean, median, standard deviation, min, max (L75-81) | Done | The pipeline now uses `calculate_statistics`; a run-level known-value test checks all five. |
| R6 | Unique run ID (L88) | Done | UUID4 plus duplicate protection. |
| R7 | Metadata storage (L89) | Done | Timestamps, status, configuration snapshot. |
| R8 | Easy retrieval and comparison of history (L90) | Done | Python API for retrieval; the report adds a numeric run-comparison table and overlay. A command-line history tool stays optional. |
| R9 | Fix errors in supplied code and explain the fix (L119) | Done | README section "Fixes to the supplied code". |
| R10 | Minimize external libraries (L120) | Done | Only the libraries listed with the supplied code are used: PyYAML, pandas, NumPy, SciPy, matplotlib and seaborn. |
| R11 | Cross-platform compatibility (L121) | Done | 3.9-only annotations replaced; README states that only Python 3.14 was run. |
| R12 | Clear, readable code (L122) | Done | `run_test` split into small methods per sampling mode. |
| R13 | Sample test results as a deliverable (L115) | Done | Two real runs and their report are committed under `sample_results/`; `results/` stays git-ignored for everyday runs. |
| R14 | README and brief design documentation (L114, L116) | Done | |
| R15 | Clear, informative result reporting (L103) | Done | A device fails when any reading fails; scripted scenario runs have their own report; one summary table; mean and standard-deviation band; run-comparison table. |

Optional items in the specification (Bonus): visualization, advanced
visualization, error simulation, configuration-driven testing, performance
consistency, relative accuracy. All but relative accuracy are implemented;
that one needs a trusted reference measurement (see the README's assumptions).

### Verification limits

- The supported Python version is stated from what was verified. The suite
  runs on Python 3.14. Python 3.8 is not available on the development machine
  and a container runtime is not accessible, so 3.8 was never run. The
  specification asks only for cross-platform compatibility (L121); it names no
  Python version. The code avoids Python 3.9+ syntax and the README states
  which versions were actually run.
- The README mentions a manual live emulator campaign. Its evidence is the
  archived JSON in the local, git-ignored `results/` directory, not the
  repository.

### Completed phases

#### Phase 1: Infrastructure
- Validated YAML configuration for sampling, devices, analysis, and results.
- Aligned emulator ports and commands with the three supplied emulators.
- Reused the supplied shared testing framework and client.
- Implemented emulator startup and readiness checks in the runner, and
  scripted fault scenarios (T19) instead of changing the supplied emulators.
- Added count-based and duration/frequency sampling modes.
- Added measurement statistics, explicit per-reading outcomes, and error
  handling.
- Archived each run as one JSON file containing all three ammeters.
- Generated a self-contained HTML report from the archived run.

#### Phase 2: Requirement-based automated scenarios
- Tests cover measurement requests and responses for all three devices,
  sample counts and timing, statistics, result storage/retrieval, and error
  handling.
- Simulated failures have a configurable exact count per ammeter and are
  identified in the JSON results and report.
- Run the suite from this directory with:

  ```sh
  python -m unittest discover -s tests -v
  ```

See the README's coverage table for each test group and its success condition.

## Current operating configuration

The default configuration requests 50 measurement attempts per ammeter,
injects three random faults per ammeter by switching real emulators off or
into fault modes (seeded and recorded), uses a 2-second client timeout and
stops sampling a device after 5 failed requests in a row. All are configurable
in [`config/config.yaml`](config/config.yaml). Count-based sampling is the
default; count with a frequency and duration/frequency sampling are also
supported.

Each run is archived as JSON with a log file, and the HTML report presents
all three devices, the automated test results and, if configured, up to five
recent runs. The moving average and mean band describe randomized emulator
output; they are not a physical accuracy assessment or a forecast.

## Decisions and constraints

- Keep the supplied framework and `unittest`; pytest and Allure are not needed
  for this POC.
- Keep JSON files as the run archive; a database is out of scope unless future
  volume, concurrency, querying, or retention needs justify one.
- Draw the report graphs with seaborn and matplotlib, embedded as images in the HTML.
- Treat readings as numeric amperes, which may be fractional. The configured
  sample count, not the current value, is an integer.
- Validate readings against numeric validity and configured emulator bounds.
  Do not claim physical accuracy without a trusted calibrated reference.
- Use sample standard deviation; at least two numeric readings are required
  for that statistic.
- Produce failures by controlling the real emulators, never by relabelling a
  valid reading. Injected faults are reported separately from real failures
  and do not fail a device.
- Report consistency as the coefficient of variation; claim no accuracy.
- Every configuration key must have an effect or be removed (audited in T18).

## Remaining work, in order

Completed tasks T1-T7, T9-T11 are listed in git history (see the tracker above
for the requirements they closed). Each open task is one commit and ends with
the test suite passing.

| Task | What | Status |
| --- | --- | --- |
| T12 | Emulator control: stop and restart a server, and server-side fault modes. | Superseded by T19 (the supplied emulators stay unchanged) |
| T13 | Fault-injection engine in the configuration, applied to real emulators; also added `request_timeout_seconds`. | Replaced by T19 (`request_timeout_seconds` stays) |
| T14 | Circuit breaker (`max_consecutive_failures`), so an unresponsive device cannot stall a run. | Done |
| T15 | Align the report, the JSON edit tool and tests with injected faults. | Superseded by T19 (the edit tool was removed) |
| T16 | README section "Assumptions and requirement ambiguities". | Done |
| T17 | Consistency metric (coefficient of variation) per device and run: the "performance consistency" bonus. | Done |
| T18 | Audit for unused or duplicated code and configuration, make documentation and report text match the final behavior, regenerate the sample results. | Done |
| T19 | **External results simulator** (`--scenario file.json`): scripted faults and expected results, no emulators, a separate report (`latest_scenario.html`) with an Expected column. Replaces the fault-injection engine, the emulator fault hooks and the JSON edit tool; real runs have no simulation. | Done |
| T8 | Capacity/load experiment (see below). | Blocked: needs the load and failure definitions |

## Capacity/load experiment (required by the project owner)

This item is **not in `Exam/ammeter-test-specification.md`**; it came from the
project's decision log (listed there as a bonus). The project owner has
decided it is required, so it is tracked as required work and implemented
last. It still needs the following definitions before implementation:

- Decide whether load means total readings per run or readings per second.
- Define observable pass/fail criteria, such as missing/invalid responses,
  timeouts, emulator termination, or a latency limit.
- Keep other settings fixed, increase the load until failure, then search the
  passing/failing boundary. Repeat boundary candidates at least three times,
  archive every attempt as JSON, and report the largest consistently passing
  value rather than a one-off success.
- Chart tested load against pass/fail and elapsed time, including throughput
  or latency if collected.

## Deferred optional work

- **Performance consistency:** Compare repeated runs under fixed settings and
  report variation, for example with the coefficient of variation. This
  measures precision, not accuracy.
- **Accuracy assessment:** Requires a trusted reference measurement.
- **Run-history CLI** (`list`, `show`, `compare`).
- **Database migration:** Revisit only if JSON no longer meets operational
  needs.
