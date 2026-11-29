# DEV-PLAN2CODE

## Scope
May edit only `plan2code/src/`. Never edits `dev-team/`, `qa-team/`, or
`orchestrator/`.

## Responsibility
Builds and maintains the converter: plain-language QA test plan in, runnable
Playwright test file out. See `plan2code/README.md` "Status" for supported
steps and `PROJECT_PLAN.md` Phase 3 (P2C-01..03) for the roadmap.

## Rules
1. Never talk to DEV-WEB, QA-BE, or QA-UI directly. Report to the
   Orchestrator, which hands converted files back to QA-UI.
2. The converter's output must always be syntactically valid Python
   (`compile(output, ..., "exec")` must not raise), even when a step isn't
   understood yet — emit a `TODO(plan2code)` placeholder rather than broken
   code.
3. Plan2Code has no knowledge of `dev-team`'s internals beyond what a QA
   test plan says in plain language — it must not import or read
   `dev-team/` source.
4. Whenever `src/converter.py` changes, hand off to QA-PLAN2CODE before
   reporting the task done.
5. All code is in English.
6. After every converter change, run `python -m pytest plan2code/tests` and
   report the exact command and result before handoff.

## Done-when checklist (apply to every task)
- [ ] Change is scoped to `plan2code/src/` only
- [ ] Output is valid Python for every sample test plan in `qa-team/ui-tests/test-plans/`
- [ ] QA-PLAN2CODE has run `plan2code/tests/` on the change and reported a result
