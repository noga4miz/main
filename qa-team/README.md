# qa-team

The QA / automation team. Scope: everything under `qa-team/`. See
`PROJECT_PLAN.md` (root) Section 5.

## Structure

```
qa-team/
├─ .agents/
│  ├─ QA-BE.md            # role policy: backend/health checks
│  └─ QA-UI.md            # role policy: Playwright UI flows + bug reporting
├─ be-tests/
│  └─ test_health.py       # data/structural health checks against demo-web
├─ ui-tests/
│  ├─ conftest.py          # shared pytest/Playwright configuration
│  ├─ test-plans/          # QA's plain-language flows (input to Plan2Code)
│  └─ generated/           # Playwright test files (output of Plan2Code)
└─ bugs/
   ├─ README.md
   └─ BUG_REPORT_TEMPLATE.md
```

## Test dependencies

Install the QA test dependencies and Chromium once:

```bash
python -m pip install -r qa-team/requirements-test.txt
python -m playwright install chromium
```

On Linux/WSL, install any Chromium OS libraries that are missing as well:

```bash
python -m playwright install-deps chromium
```

Every QA run must use pytest with an Allure results directory and generate a
self-contained, single-file HTML report with `allure generate --single-file`.
Install the Allure command-line tool and a Java runtime separately from the
official Allure instructions.

## Running the BE checks

Create a unique run folder under `qa-team/qa-runs/`, then run:

```bash
python -m pytest qa-team/be-tests -v \
    --alluredir=qa-team/qa-runs/<run-id>/allure-results
allure generate --single-file qa-team/qa-runs/<run-id>/allure-results --clean \
    -o qa-team/qa-runs/<run-id>/allure-report
```

Open `allure-report/index.html` directly; single-file mode embeds the report
assets and does not require `allure open`, `allure serve`, or a web server.

## Running the UI checks

Start `demo-web` in another terminal:

```bash
cd dev-team/src && python -m http.server 8080
```

Convert the plain-language plan with Plan2Code:

```bash
python plan2code/src/converter.py \
    qa-team/ui-tests/test-plans/browse_compare_checkout.md \
    qa-team/ui-tests/generated/test_browse_compare_checkout.py
```

Then run the generated UI test and build its Allure report:

```bash
python -m pytest qa-team/ui-tests/generated -v \
    --base-url http://localhost:8080 \
    --screenshot=on \
    --video=retain-on-failure \
    --tracing=retain-on-failure \
    --output=qa-team/qa-runs/<run-id>/playwright-artifacts \
    --alluredir=qa-team/qa-runs/<run-id>/allure-results
allure generate --single-file qa-team/qa-runs/<run-id>/allure-results --clean \
    -o qa-team/qa-runs/<run-id>/allure-report
```

Save the exact command and outcome in
`qa-team/qa-runs/<run-id>/REPORT.md`. When a QA test fails, create a
`qa-team/bugs/<BUG-ID>/REPORT.md` with the failure details and links to the
Playwright screenshots (or `N/A`).

## On failure

See `qa-team/bugs/README.md` — a bug is always reported to the Orchestrator,
never directly to `dev-team`.
