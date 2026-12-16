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

The required POC workflow and the automated coverage for the documented
acceptance criteria are complete.

### Phase 1: Infrastructure — complete

- Validated YAML configuration for sampling, devices, analysis, and results.
- Aligned emulator ports and commands with the three supplied emulators.
- Reused the supplied shared testing framework and client.
- Implemented emulator startup, readiness checks, and cleanup in the runner.
- Added count-based and duration/frequency sampling modes.
- Added measurement statistics, explicit per-reading outcomes, and error
  handling.
- Archived each run as one JSON file containing all three ammeters.
- Generated a self-contained Plotly HTML report from the archived run.

### Phase 2: Requirement-based automated scenarios — complete

- Tests cover measurement requests and responses for all three devices,
  sample counts and timing, statistics, result storage/retrieval, and error
  handling.
- Simulated failures have a configurable exact count per ammeter and are
  identified in the JSON results and report.
- Failed readings remain visible in the report, but are excluded from the
  connecting line, moving average, and projection.
- Run the automated suite from this directory with:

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

## Deferred optional work

These items are not required to complete the current assignment scope:

- **Capacity/load experiment:** First agree whether to measure total readings
  per run or readings per second. Define observable pass/fail criteria, such
  as missing/invalid responses, timeouts, emulator termination, or a specified
  latency limit. Keep other settings fixed, increase the load until failure,
  then search the passing/failing boundary. Repeat boundary candidates at
  least three times, archive every attempt as JSON, and report the largest
  consistently passing value rather than a one-off success.
- **Load visualization:** If the load experiment is approved, chart tested
  load against pass/fail and elapsed time; include throughput or latency if
  collected.
- **Performance consistency:** Compare repeated runs under fixed settings and
  report variation. This measures consistency, not accuracy.
- **Accuracy assessment:** Requires a trusted reference measurement.
- **Database migration:** Revisit only if JSON no longer meets operational
  needs.

No additional mandatory implementation work is currently identified against
the assignment acceptance criteria. Any optional expansion should be agreed
and documented before implementation.
