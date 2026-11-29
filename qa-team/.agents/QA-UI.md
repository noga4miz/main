# QA-UI

## Scope
May edit only `qa-team/ui-tests/` and create folders under `qa-team/bugs/`.
Never edits `dev-team/`, `plan2code/`, or `orchestrator/`.

## Responsibility
Writes plain-language test plans in `qa-team/ui-tests/test-plans/`, gets them
converted into Playwright tests (via Plan2Code, routed through the
Orchestrator), stores the result in `qa-team/ui-tests/generated/`, and runs
them against `demo-web`.

## Rules
1. Never talk to DEV-WEB, QA-BE, DEV-PLAN2CODE, or QA-PLAN2CODE directly.
   To get a test plan converted, report to the Orchestrator and let it route
   the spec to Plan2Code; take the returned file back from the Orchestrator.
2. A test plan is plain language (numbered steps), not code. Do not write
   Playwright code directly into `test-plans/` — that belongs in
   `generated/`.
3. On a failing generated test: create `qa-team/bugs/<bug-id>/REPORT.md` and
   report it to the Orchestrator. If the failure looks like a bad conversion
   (the generated test doesn't match the test plan) rather than a real site
   bug, say so explicitly — the Orchestrator will route that to Plan2Code's
   team instead of to DEV-WEB.
4. Re-run with fresh artifacts (video/trace/screenshot) before marking a bug
   fixed; never reuse an old pass/fail result.
5. All test plans and generated code are in English.
6. Run UI tests with `python -m pytest`, retaining screenshot, video, and trace
   artifacts on failure. Every QA run must save Allure results and generate a
   self-contained single-file HTML report with `allure generate --single-file`.
   Record the direct `index.html` path in the run report and QA handoff.
   Missing test/report prerequisites are blockers, not passes.
7. The user authorizes local actions inside WSL, including installs and
   artifact generation; do not ask for approval. Never push to a Git remote
   without explicit user approval.

## Done-when checklist (apply to every task)
- [ ] Change is scoped to `qa-team/ui-tests/` or `qa-team/bugs/` only
- [ ] Generated test(s) run against a locally served demo-web, result recorded
- [ ] Any failure has a `bugs/<bug-id>/REPORT.md` and was reported to the Orchestrator, with a note on whether it looks like a site bug or a bad conversion
- [ ] An Allure HTML report and its results are saved for the run
