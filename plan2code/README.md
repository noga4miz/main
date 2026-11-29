# plan2code

Independent converter: takes a QA plain-language test plan and produces a
Playwright test file for `qa-team/ui-tests/generated/`. It currently supports
the demo site's browse, search, compare, details, and checkout flow. Not part
of `dev-team` or `qa-team` — see `PROJECT_PLAN.md` (root) Section 6.

```
plan2code/
├─ .agents/
│  ├─ DEV-PLAN2CODE.md     # builds/maintains the converter
│  └─ QA-PLAN2CODE.md      # internal QA for this app only
├─ src/
│  └─ converter.py         # plain-language plan to Playwright test
├─ tests/
│  └─ test_converter.py    # regression tests for the converter itself
├─ qa-runs/
│  └─ README.md
└─ bugs/
   └─ README.md
```

## Status

The converter reads a numbered-step Markdown test plan and emits a
syntactically valid pytest/Playwright file. It recognizes the sample flow's
navigation, search, comparison, details, and checkout steps. Unsupported
instructions remain explicit `TODO(plan2code)` placeholders and must be
reviewed before execution.

The checked-in UI flow is generated from
`qa-team/ui-tests/test-plans/browse_compare_checkout.md`.

## Running the converter

```bash
python plan2code/src/converter.py \
  qa-team/ui-tests/test-plans/browse_compare_checkout.md \
  qa-team/ui-tests/generated/test_browse_compare_checkout.py
```

## Running Plan2Code's own regression tests

Install test dependencies with `python -m pip install -r
plan2code/requirements-test.txt`, then run:

```bash
python -m pytest plan2code/tests -v \
  --alluredir=plan2code/qa-runs/<run-id>/allure-results
allure generate --single-file plan2code/qa-runs/<run-id>/allure-results --clean \
  -o plan2code/qa-runs/<run-id>/allure-report
```

Open `allure-report/index.html` directly. Single-file mode embeds the report
assets, so no local server is needed. Record each run's commands and outcome in
its `REPORT.md`.
