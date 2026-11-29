# qa-team/bugs

Create a dedicated folder for every failed QA-BE or QA-UI test:

```
bugs/
└─ <BUG-ID>/
   └─ REPORT.md        # copy of BUG_REPORT_TEMPLATE.md, filled in
```

`<BUG-ID>` is a short, stable slug, for example
`2026-11-29-checkout-total-mismatch`. Every `REPORT.md` must have **Title**,
**ID**, **Status**, **Description**, **Failure output / reproduction**, and
**Screenshots** sections. Include the exact pytest command and concise
failure output, numbered reproduction steps, and links or explicit paths for
screenshots; write `N/A` when no screenshot is available. Start with
`BUG_REPORT_TEMPLATE.md`. Report the failure to the Orchestrator, including
whether it appears to be a product defect or (for UI tests) a bad test
conversion.

Every QA run must produce a self-contained, single-file Allure report. Save
the pytest Allure results, generate the report with
`allure generate --single-file`, and record the exact command and direct
`index.html` path in the QA handoff. A failed test still requires a bug report
even when its Allure artifacts are attached. Plan2Code's internal QA run
records stay in `plan2code/qa-runs/` under that team's scope.

## Flow (see PROJECT_PLAN.md Section 5.3)

1. A QA test fails; a skipped, blocked, or not-run test is not a pass and
   should be reported as a blocker when appropriate.
2. The QA agent creates `bugs/<BUG-ID>/REPORT.md` from
   `BUG_REPORT_TEMPLATE.md`, including the failure output, reproduction, and
   screenshot references (or `N/A`).
3. The QA agent reports the bug **to the Orchestrator only** — never directly
   to DEV-WEB.
4. The Orchestrator writes a fix task brief to DEV-WEB.
5. The owning development agent fixes it, runs its owning tests after the
   change, and reports the exact test command and result to the
   Orchestrator.
6. The Orchestrator asks the same QA agent to re-verify. On success, the QA
   agent reruns its tests and produces a fresh Allure report, then sets
   `Status` to `fixed` in the same `REPORT.md` only after successful
   verification.

Bug folders are never deleted; they are the audit trail of what was found and
when it was fixed.
