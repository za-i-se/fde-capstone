# ADR 0027: The pipeline runs what a change needs: a newer push replaces the run before it, and a change of listed documents gets the document checks only, measured from the last release

- Status: Accepted (2026-12-14). Extends ADR 0021. On 2026-12-17 the repository was made public at the instructor's direction, so the pipeline's minutes are no longer counted against an allowance; the month's allowance had run out that day. The decisions below stay: they save waiting time, and a change of documents still gets its checks.
- Requirements: CICD-01, CICD-02, CICD-05

## Context

The pipeline (ADR 0021) runs three gates side by side and builds a release behind them. It runs on hosted runners, and the repository is private, so every minute counts against the plan's allowance of 2,000 minutes a month.

Measured on 2026-12-14 from the run records of the month:

- 58 runs, 693 minutes when each job is rounded up to a whole minute (the way the minutes are counted). About 1,300 minutes are left, and the presentation is still ahead.
- One run costs 26 minutes: functional gate 14, security gate 7, quality gate 3, release 2. The functional tests alone take 764 seconds.
- Twice so far a push followed another within minutes and both runs went to the end. The last time, the first run was already known to fail (its secret scan had failed) and still cost 16 minutes.
- The work that remains (documents, the evidence pack, the presentation) is mostly text.

Nothing in the gates may be weakened to save minutes: the gates are the evidence.

## Options considered

- **Leave it.** About 50 more runs fit. The pace of one day (547 minutes on 12-14) would use what is left in under three days.
- **Skip the whole pipeline for documents** (`paths-ignore` on `docs/**` and `*.md`). Simple, and wrong twice: the policy manuscripts are Markdown and are test input, and `docs/evidence` is read by the quality gate and by the application ([rules.py](../../src/riskcopilot/scoring/rules.py), [gates.py](../../src/riskcopilot/release/gates.py)). And a document can hold a secret, so the secret scan must still run.
- **A scope decided inside the pipeline, compared with the commit before.** Combined with replacing older runs, this lets untested code through: a code push whose run is replaced by a documents push would never be tested, and a documents push after a failed code push would show green.
- **A scope decided inside the pipeline, compared with the last release.** Chosen.
- **Make the tests faster.** Measured locally: of the 341 seconds of the functional tests, nearly all is in about 30 tests and in building a seeded database once per module (8 to 14 seconds, about ten times). Sharing that would save three to four minutes of a run and means reworking the test fixtures. Not now.
- **Fewer gates or tests, a public repository, a runner of our own.** No: weaker evidence, against the rules of the training, or time better spent elsewhere.

## Decision

- **A newer push to the same branch replaces the run before it** (`concurrency` with `cancel-in-progress`). The `gate-demo/*` branches are left out: their runs are the evidence that a gate stops a change.
- **One short job runs first and decides the scope** ([ci_scope.py](../../scripts/ci_scope.py)): `documents` or `code`.
- **Documents are named one by one**: `docs/adr/`, `docs/plan/`, `docs/vuln/`, `README.md` and the two requirements matrices. Anything else is code, a new folder of documents included until it is added to the list.
- **The change is measured from the nearest earlier commit that has a release artifact**, the thing only a run that passed all three gates leaves behind. A commit whose run was replaced or failed has none, so the next push still contains it. A rename is read as a removal and an addition, so a file moved out of the code is seen.
- **When the answer cannot be found, it is `code`**: not a push, no earlier release, a command that failed.
- **A change of documents runs the two checks that read documents**, in the same job: the secret scan over the whole history and the requirements matrix against the brief. The gates are skipped and no release is built: the release before it stays the release.
- **Before a push, the same checks run locally in one command** (`make prepush && git push`), so a push that would fail is not sent. This is the answer to the run of 12-14 that was pushed with a failed secret scan.

## Checked (2026-12-14)

- Tests ([test_ci_scope.py](../../tests/test_ci_scope.py)): listed documents give `documents`; one path outside the list gives `code` (source, a test, a policy manuscript, evidence, the brief, an unlisted folder, the workflow, the lock file); an empty change gives `code`. In a real repository built by the test: documents pushed after a code commit without a release give `code` and name the code file; after a release they give `documents`; a file moved from the code into `docs/adr/` gives `code`. Not a push, no release and a failing lookup give `code`. The workflow is read back: each gate waits for the scope, the release needs all three gates, `gate-demo/*` is not cancelled.
- Against the real repository, before the change was pushed: `scope=code: 10 changed since release 00ef778`; with a repository that does not exist: `scope=code: the comparison could not be made`.
- The run of the change itself ([run 49328355266](https://github.com/za-i-se/fde-capstone/actions/runs/49328355266), commit `94cd1ab`): the scope job took 6 seconds and said `scope=code: 8 changed since release ee5b106, among them .github/workflows/ci.yml`; all three gates and the release ran and passed. 28 minutes were counted (scope 1, functional 12, security 9, quality 4, release 2).
- The first push of documents only was the commit that added the line above ([run 49331401203](https://github.com/za-i-se/fde-capstone/actions/runs/49331401203), commit `fb7abbd`): the scope job said `scope=documents: 1 changed since release 94cd1ab, all of them listed documents`, ran the secret scan and the requirements check, and ended after 12 seconds; the three gates and the release were skipped. One minute was counted, against 28.
- What the two changes would have saved on the 58 runs of the month: 22 minutes (replaced runs) and 9 minutes (three pushes of documents out of 44). The saving is ahead, not behind: it depends on the documents still to be written and on pushing once per step.

## Trade-offs

- **Every run pays one more minute** for the scope job. Two pushes of documents pay for about fifty runs.
- **A commit of documents has no release of its own.** The latest run of the branch may be a short one; the release of record is the last run that built one.
- **A replaced run stays in the history as cancelled.** For the bad-release drill, a run has to end before the next push.
- **The list is kept by hand.** Forgetting a folder costs minutes, not safety.
- **The last release is looked for among the newest hundred artifacts and 200 commits back.** Past that, the answer is `code`.
- **The scope job trusts the artifact name.** Only the release job uploads under it, and only this repository's workflow can.

## Where in the code

- [.github/workflows/ci.yml](../../.github/workflows/ci.yml): `concurrency`, the job `scope`, the condition on each gate
- [scripts/ci_scope.py](../../scripts/ci_scope.py): `scope_of`, `last_release`, `changed_since`, `decide`
- [tests/test_ci_scope.py](../../tests/test_ci_scope.py)
- [Makefile](../../Makefile): `prepush`
