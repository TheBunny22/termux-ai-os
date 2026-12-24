Investigate the reported bug.

Reproduce it where possible.
Trace the actual root cause.
Identify all affected components.
Implement the smallest safe correction.
Add a regression test.
Run the relevant test suites.
Verify that unrelated functionality still works.

Do not hide exceptions or suppress test failures.

QA (AGENTS.md section 8): read the bug-reproduction skill in
.skills/qa-skills/skills/. Confirm that the regression test fails
without the fix and passes with it.
