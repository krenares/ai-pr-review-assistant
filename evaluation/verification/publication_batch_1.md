# Publication batch 1 — Step 14.5

Historical batch-1 evidence below is preserved. Step 14.5B later separately authorized and published the remaining eleven; see publication_batch_2.md and publication_registry.md. The batch-1 JSON evidence and PRs were not changed.

The project owner approved all 15 labels/assumptions as project-owner review, explicitly not independent expert validation, and authorized exactly three new draft PRs. Approval recording time/source are in ground_truth.json. The other eleven new cases are unpublished and unauthorized; their PR URLs and commit SHAs remain null.

| Case | Actual PR | Baseline branch | Baseline commit | Head branch | Head commit |
| --- | --- | --- | --- | --- | --- |
| PY-02 | [PR #2](https://github.com/krenares/ai-pr-review-test-cases/pull/2) | `benchmark/base/py-02` | `8cb6a3b175b3b5ab4dae0f7c60fe701f856eefba` | `benchmark/change/py-02` | `db59d782318a1f720f09a279baf4c68e28c5022e` |
| CS-02 | [PR #3](https://github.com/krenares/ai-pr-review-test-cases/pull/3) | `benchmark/base/cs-02` | `fd3021bf4cba83485155261985a17b1d70902c58` | `benchmark/change/cs-02` | `ee6caa165ab60cf728a3c5d37c716abeeca20477` |
| TS-03 | [PR #4](https://github.com/krenares/ai-pr-review-test-cases/pull/4) | `benchmark/base/ts-03` | `1553b505a4d0aee3bc249dea92dfb36fae22c36e` | `benchmark/change/ts-03` | `459223e497b8dda767acaa0d1d3067dcf85647a7` |

All three PRs were read back as open/draft, unmerged, with no auto-merge and exactly one modified source file. Each head has its own baseline as its sole parent/merge-base. Baselines are independent children of the unchanged anchor. No benchmark answer keys, tests, credentials, settings or other source files were added to their PR diffs. Unchanged anchor files are the existing synthetic repository files.

Full evidence, UTC publication/verification times, raw/canonical/GitHub patch hashes, blob IDs, source SHA-256 values, before/after refs and verification status are in [publication_batch_1.json](publication_batch_1.json). The GitHub patch hash is over the exact decoded REST pull-files `patch` string encoded UTF-8; it is separate from the existing canonical local unified-diff hash and raw Git diff hash. Each GitHub patch was locally applied as data and reconstructed the exact head lines; full remote baseline/head blobs matched the saved bytes. No repository code was executed by this check.

Preflight found only main and the pilot branch, no protected branches/rulesets, no workflows/active webhooks, and auto-merge disabled. No repository settings changed. The six new refs are the authorized pairs only. New PR numbers are actual GitHub responses, not predicted values.

Remote main remains `e989052ab98731fe35da0fcc41c264bb6ace6e6c`. Pilot PR #1 remains open with its existing title/body and head `e465822732f1c1c66c75f72333a099a8e6f5a5ed`, base/merge-base `e989052ab98731fe35da0fcc41c264bb6ace6e6c`. The synthetic checkout stayed on its original pilot branch with a clean working tree; commits were prepared through a separate temporary Git index rather than changing that checkout. A verified GitHub noreply author identity avoided publishing personal email addresses.

Known process limitation: refs are not protected; draft prevents merging while draft, but a repository writer can change status or move refs. Do not merge, retarget, update or delete these branches; recheck all revisions/hashes before evaluation. No independent expert validation is claimed. No AI requests, Semgrep scans, database changes, installations, main-application commits or pushes occurred.
