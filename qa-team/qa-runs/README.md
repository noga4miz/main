# QA run artifacts

Each QA run gets a unique directory containing its Allure results, generated
single-file HTML report, and a concise `REPORT.md` with the command and
outcome. Open the Allure `index.html` directly; it does not need a server:

```
qa-runs/
└─ <UTC-run-id>/
   ├─ REPORT.md
   ├─ allure-results/
   └─ allure-report/
      └─ index.html
```

These are local run artifacts. If pytest fails, also create a dedicated bug
folder under `qa-team/bugs/<BUG-ID>/` from `BUG_REPORT_TEMPLATE.md`, including
the screenshot artifact path or `N/A`.
