# plan2code/qa-runs

Run records created by QA-PLAN2CODE whenever `plan2code/src/` changes:

```
qa-runs/
└─ <UTC-run-id>/
   ├─ REPORT.md     # command run, pass/fail per test, bug link if any
   └─ allure-report/
      └─ index.html # self-contained single-file report
```

This is separate from `qa-team/bugs/` — a converter or test-generation defect
gets a report under `plan2code/bugs/<BUG-ID>/` and is reported to the
Orchestrator for routing to DEV-PLAN2CODE, not DEV-WEB. Missing environment
prerequisites are blockers, not bugs. Generate reports with
`allure generate --single-file`; open `index.html` directly without a server.
