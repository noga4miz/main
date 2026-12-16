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
| R10 | Minimize external libraries (L120) | Done | PyYAML is required; Plotly is optional (graphs only) and the report works without it. |
| R11 | Cross-platform compatibility (L121) | Done | 3.9-only annotations replaced; README states that only Python 3.14 was run. |
| R12 | Clear, readable code (L122) | Done | `run_test` is long; acceptable for a POC. |
| R13 | Sample test results as a deliverable (L115) | Done | Two real runs and their report are committed under `sample_results/`; `results/` stays git-ignored for everyday runs. |
| R14 | README and brief design documentation (L114, L116) | Done | |
| R15 | Clear, informative result reporting (L103) | Done | Real and simulated failures are separate and only real ones fail a device; one summary table; mean and standard-deviation band; run-comparison table. |

Optional items in the specification (Bonus): visualization, advanced
visualization, error simulation, configuration-driven testing, performance
consistency, relative accuracy. Only the first four are implemented.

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
- Implemented emulator startup, readiness checks, and cleanup in the runner.
- Added count-based and duration/frequency sampling modes.
- Added measurement statistics, explicit per-reading outcomes, and error
  handling.
- Archived each run as one JSON file containing all three ammeters.
- Generated a self-contained Plotly HTML report from the archived run.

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

The default configuration requests 50 measurement attempts per ammeter and
injects three simulated failures per ammeter. Both settings are configurable
in [`config/config.yaml`](config/config.yaml). Count-based sampling is the
default; duration/frequency sampling is also supported.

Each run is archived as JSON, and the HTML report presents all three devices.
The report defaults to the latest run and can compare up to five recent runs.
Trend lines describe randomized emulator output; they are not a physical
accuracy assessment or a reliable forecast.

## Decisions and constraints

- Keep the supplied framework and `unittest`; pytest and Allure are not needed
  for this POC.
- Keep JSON files as the run archive; a database is out of scope unless future
  volume, concurrency, querying, or retention needs justify one.
- Use Plotly for interactive charts embedded in the HTML report.
- Treat readings as numeric amperes, which may be fractional. The configured
  sample count, not the current value, is an integer.
- Validate readings against numeric validity and configured emulator bounds.
  Do not claim physical accuracy without a trusted calibrated reference.
- Use sample standard deviation; at least two numeric readings are required
  for that statistic.

## Remaining work, in order

Small, low-risk tasks first; each is one commit and updates the tracker above.

1. T2 (done): Python version statement and 3.8-safe annotations (R11).
2. T3 (done): README section listing the fixes made to the supplied code (R9).
3. T4 (done): Automated proof for `main.py`, live emulator integration, and real
   statistics (R1, R3, R5).
4. T5 (done): Curated sample results in the repository (R13).
5. T6 (done): Count mode with a configured sampling frequency (R4).
6. T7 (done): Redesigned HTML report (R15, R8, R10): real vs simulated failures,
   mean and standard-deviation band instead of a "projection", run-comparison
   table.
7. T9 (done): The report includes the automated test results, grouped by
   requirement, and `run_tests` runs the suite first (R15).
8. T10 (done): `report_tool` rebuilds the report from saved JSON and edits a
   copy of a run (faults, outliers) to preview every failure type.
9. T11 (done): `TestLogger` completed and wired into the runner and framework:
   one log file per run, failures with reasons, name recorded in the JSON.
10. T8: Capacity/load experiment (see below).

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
