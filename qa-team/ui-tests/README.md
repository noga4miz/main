# QA UI tests

The generated browser journey uses pytest and the `pytest-playwright` fixtures.
Its short pytest test delegates browser actions, assertions, logs, screenshots,
and reusable journey processes to `UiAutomation` in `ui_automation.py`.
The plugin creates and closes the browser, browser context, and `page`; the
test never uses Selenium. The default browser is headless Chromium. Use
`--browser chromium` to select Chromium explicitly, `--headed` for a visible
browser, `--ui-viewport-size WIDTH HEIGHT` to set the viewport, and
`--base-url` to select the running demo-web instance.

Generated tests import the shared helper and supply journey values:

```python
from ui_automation import UiAutomation

UiAutomation(
    page, base_url, ui_run_dir, browser_config=ui_browser_config
).browse_compare_checkout(
    search_term="Aster",
    expected_results=(
        ("phone-card-aster-p1", "Aster P1", "$499"),
        ("phone-card-aster-p1-pro", "Aster P1 Pro", "$799"),
    ),
    checkout_phone="Aster P1",
    expected_total="$499",
)
```

## Install prerequisites

Run these commands from the repository root:

```bash
python3 -m pip install -r qa-team/requirements-test.txt
python3 -m playwright install chromium
```

If Chromium reports missing Linux libraries, install them with
`python3 -m playwright install-deps chromium`. Allure reporting also requires
the Allure CLI and Java; check availability with `allure --version` and
`java -version`.

## Start the demo app

In a separate terminal, from the repository root:

```bash
python3 -m http.server 8080 --directory dev-team/src
```

The test uses `http://127.0.0.1:8080` as its base URL.

## Run the journey and generate an Allure report

Run from the repository root. The path below is a unique example run ID;
choose a new run directory for subsequent runs so reports and retained
artifacts are not mixed.

```bash
python3 -m pytest qa-team/ui-tests/generated/test_browse_compare_checkout.py -v \
  --browser chromium \
  --base-url http://127.0.0.1:8080 \
  --ui-viewport-size 1440 900 \
  --ui-run-dir qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z \
  --screenshot=only-on-failure \
  --video=retain-on-failure \
  --tracing=retain-on-failure \
  --output=qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/playwright-artifacts \
  --alluredir=qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/allure-results
```

The browser is headless by default. Add `--headed` to the pytest command to
show Chromium. The run directory receives a detailed `ui-test.log` and the
journey's key screenshots; screenshots, trace, and video are also retained
by pytest-playwright when the test fails. Journey data, screenshots, and the
run log are attached to the Allure result.

Generate a self-contained, single-file report:

```bash
allure generate --single-file \
  qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/allure-results \
  --clean \
  -o qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/allure-report
```

Open the report directly with:

```bash
xdg-open qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/allure-report/index.html
```

## Inspect screenshots, traces, videos, and logs

List the run artifacts:

```bash
find qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z -type f -print
```

Open the key journey screenshots:

```bash
xdg-open qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/screenshots/01-aster-search-results.png
xdg-open qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/screenshots/02-phone-comparison.png
xdg-open qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/screenshots/03-aster-p1-details.png
xdg-open qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/screenshots/04-aster-p1-checkout.png
```

Read the detailed action log:

```bash
less qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/ui-test.log
```

On failure, inspect a retained Playwright trace and video (the trace and video
files are created under `playwright-artifacts/`):

```bash
python3 -m playwright show-trace qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/playwright-artifacts/<trace-file>.zip
xdg-open qa-team/qa-runs/ui-browse-compare-checkout-20261129T1435Z/playwright-artifacts/<video-file>.webm
```
