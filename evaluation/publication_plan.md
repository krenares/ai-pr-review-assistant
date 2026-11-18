# Current authorization and execution status

Both explicitly approved batches are complete: three cases in Step 14.5, then eleven in Step 14.5B. All fourteen new cases are open draft PRs with dedicated frozen base/head pairs; the existing pilot remains unchanged. All labels/assumptions are project-owner approved, not independently expert-validated. Actual refs, SHAs, source/diff/patch hashes and before/after inventory are in verification/publication_batch_1.json and verification/publication_batch_2.json; the complete mapping is verification/publication_registry.md. The original design below is historical planning context, not authority for additional actions. No evaluations, merges or further publication are authorized.

# Benchmark publication plan — original design, both approved batches complete

Target: https://github.com/krenares/ai-pr-review-test-cases (public synthetic repository). **The original Step 14.4 plan created no branches or PRs. Step 14.5 subsequently authorized and completed only PY-02, CS-02 and TS-03; see verification/publication_batch_1.md.** Obtain explicit approval for the planned 14 PRs and 28 branch refs before taking those actions. Publication does not authorize AI requests or Semgrep scans. No repository security/visibility changes are proposed for immediate execution.

## Available local repository evidence

`verification/pilot_evidence.json` confirms the earlier read-only observation: public repository, open PR #1, one changed root source file `calculator.py`, neutral title/description, head `e465822732f1c1c66c75f72333a099a8e6f5a5ed`, and base/merge-base `e989052ab98731fe35da0fcc41c264bb6ace6e6c`. Local evidence was inspected; no new remote inventory or outside-project checkout access was performed in this planning step. Current remote branch inventory, default-branch tip, workflows, settings and other root files are not established by this capture. Do not infer their current state or assume branch names are unused.

Before authorized publication, inspect the target repository/checkout read-only, verify all existing refs/PRs, default branch, root contents, attributes/filters, workflows/bots and write target. Stop on conflicts, unexpected contents, branch-name reuse, unsafe automation, or pilot revision drift. Existing outside-project checkout access must remain within its authorized scope. Never copy the private Capstone working tree, configuration, tests/answers, backup files or secrets into the public repository.

## Recommended topology: one independent base/head pair per case

Do not add all baselines to main, stack cases, or target all heads at a moving main. For each new case, start from a single approved immutable repository anchor (the observed pilot base SHA is a candidate, not a claim about today's main), create a baseline commit adding only that case's exact baseline source, and create one child commit replacing only that source with its exact head snapshot. Point the PR at its own baseline branch, not main.

```text
approved frozen anchor (main is not advanced)
  +-- B_PY-02 [benchmark/base/py-02] -- H_PY-02 [benchmark/change/py-02]
  +-- B_PY-03 [benchmark/base/py-03] -- H_PY-03 [benchmark/change/py-03]
  +-- ... independently for each remaining new case
```

B_* and H_* are symbolic placeholders, not invented SHAs. Each H has exactly its B as parent; its merge-base with the target B must equal B. The comparison then contains one modified file and one scenario, while baseline addition is outside the PR diff. Keep the source at its existing manifest basename in the repository root so paths and canonical local diff headers remain stable. Cases are isolated by branches, not by putting the whole dataset into one shared tree. Existing anchor files are unchanged and outside the changed-file analysis scope.

The source in B must match `fixtures/<case>/baseline/<file>` byte-for-byte; H must match the corresponding head. New baseline/head commits and refs are planned only. GitHub permits explicit base selection and displays merge-base comparisons; see [GitHub branch comparison guidance](https://docs.github.com/en/pull-requests/reference/branches).

| Case | Proposed base ref | Proposed head ref | Only changed path in PR | Proposed neutral title |
| --- | --- | --- | --- | --- |
| PY-02 | `benchmark/base/py-02` | `benchmark/change/py-02` | `expression.py` | Update numeric parsing |
| PY-03 | `benchmark/base/py-03` | `benchmark/change/py-03` | `invoice.py` | Refactor invoice calculation |
| JS-01 | `benchmark/base/js-01` | `benchmark/change/js-01` | `sum.js` | Adjust array iteration |
| JS-02 | `benchmark/base/js-02` | `benchmark/change/js-02` | `parse.js` | Update value parsing |
| JS-03 | `benchmark/base/js-03` | `benchmark/change/js-03` | `total.js` | Refactor total calculation |
| TS-01 | `benchmark/base/ts-01` | `benchmark/change/ts-01` | `sort.ts` | Adjust ordering implementation |
| TS-02 | `benchmark/base/ts-02` | `benchmark/change/ts-02` | `poller.ts` | Update polling lifecycle |
| TS-03 | `benchmark/base/ts-03` | `benchmark/change/ts-03` | `order.ts` | Refactor ordering helper |
| JAVA-01 | `benchmark/base/java-01` | `benchmark/change/java-01` | `ArtifactDigest.java` | Update artifact digest implementation |
| JAVA-02 | `benchmark/base/java-02` | `benchmark/change/java-02` | `Shipping.java` | Adjust shipping conditions |
| JAVA-03 | `benchmark/base/java-03` | `benchmark/change/java-03` | `Rectangle.java` | Refactor perimeter calculation |
| CS-01 | `benchmark/base/cs-01` | `benchmark/change/cs-01` | `DownloadPath.cs` | Update download path handling |
| CS-02 | `benchmark/base/cs-02` | `benchmark/change/cs-02` | `Average.cs` | Adjust average calculation |
| CS-03 | `benchmark/base/cs-03` | `benchmark/change/cs-03` | `Area.cs` | Refactor area calculation |

There are 14 planned base refs, 14 head refs, and 14 new PRs. Baseline branches themselves do not need PRs. Existing PY-01 is excluded from creation: do not change its code, refs, PR target, title, description, labels, status, or merge state. Do not advance its existing main base or touch its head. Reinspect and preserve its recorded identities. Never assign guessed PR numbers; record actual returned numbers after approved creation.

## Publication sequence after approval

1. Resolve [human label approval](ground_truth_approval_checklist.md), approve the neutral titles and branch topology, and authorize the publication scope. Confirm final toolchain pinning/revalidation policy before claiming a frozen benchmark.
2. In the dedicated synthetic repository, verify the approved anchor and unused ref names. Reinspect all source bytes/hashes, root file collisions, attributes/line-ending filters, executable modes, workflows and credential exclusions. Abort if source would change on checkout/commit; never fix it silently by changing verified fixtures.
3. For each case sequentially, create its independent B and child H, with ordinary non-revealing commit messages. Inspect the complete diff: exactly the expected modified path, normal non-executable source mode, no extra files, no rename/deletion/dependency/script/config changes. No case branch may descend from another case's B or H.
4. Verify local B/H source hashes and the canonical local diff hash before pushing only those two explicit refs. No broad `--all`/`--mirror`, force pushes, rebases, cherry-picking case chains, amend, or history rewrite. Push/commit actions need the separate next-step authorization and occur only in the synthetic repository.
5. Create a **draft** PR with explicit repository, head and case-specific base. Use neutral titles and a uniform description such as `Updates the implementation in <file>. This synthetic evaluation pull request is intentionally kept unmerged.` Do not reveal clean/defective labels, severity, expected finding, tests, or ground truth in title/body/labels/comments. Keep the defective/control mapping explicit only in the internal manifest and review documents. Ordinary source contracts remain unchanged and visible to all analyzers.
6. Keep auto-merge off and PRs in draft; do not mark ready, merge, click Update branch, retarget, or delete either branch. [GitHub documents that draft PRs cannot be merged](https://docs.github.com/en/pull-requests/reference/pull-requests), but a writer can change draft status: draft is an accidental-merge guard, not an immutable authorization boundary. Do not modify repository protection/security settings without separate approval.
7. Verify the remote PR target/head, open draft state, changed-file set, full file content, B/head/merge-base SHAs, and source hashes. Inspect without triggering our application's scan/analysis endpoints or external review bots. Recheck the pilot remains unchanged. Stop at the first mismatch; report partial publication rather than retrying/recreating or silently overwriting refs.
8. Record actual PR URLs/numbers, base/head refs, base/head/merge-base commits, file blob IDs, source SHA-256 values, diff hash formats, timestamp and dataset version. Fill only new case metadata that is actually observed. No saved application records or historical review data need changes. Freeze refs by process; every later read must reject revision/hash drift.

## Exact hashes and traceability

The current `fixtures.diff_sha256` is a **canonical local unified diff**, not GitHub's raw patch or a commit hash. Reproduce it exactly from UTF-8 source using Python `difflib.unified_diff(baseline.splitlines(True), head.splitlines(True), fromfile=<manifest basename>, tofile=<same basename>)` with the default three context lines, join with an empty string, encode UTF-8 and SHA-256. Do not normalize whitespace/newlines. Preserve this existing hash and verify published source bytes reproduce it.

Raw Git/GitHub diff representations have different headers and may have different context or truncation; never claim their hashes equal the canonical local hash. Store a separately named raw Git diff hash after fixing its format (no external diff/textconv/color, full index, three context lines, explicit prefixes and only the case path). Store the actual bounded GitHub patch/input hash separately for AI context, including any truncation status. SHA-1 Git blob/commit IDs and source SHA-256 are distinct identifiers; record all when observed.

Future publication mapping fields (not populated with fictional values now): case_id, dataset_version, repository, pr_url, pr_number, base_ref, head_ref, anchor_sha, base_commit_sha, head_commit_sha, merge_base_sha, published_file_path, baseline_blob_sha, head_blob_sha, baseline_source_sha256, head_source_sha256, canonical_diff_sha256, raw_git_diff_sha256, raw_diff_format, github_patch_sha256, publication_verified_at, draft_state, human_approval_reference. Keep unobserved fields null until real publication. The current manifest retains null PR URLs/SHAs for all 14 new cases; the mapping extension can be implemented in the approved publication task.

## Risks and fairness gates

- **Wrong target branch:** targeting main exposes baseline setup and a different change. Explicitly verify H's parent and merge-base are B and only one file changed. Multiple open refs increase selection errors; use the case/ref table and a sequential read-back checklist.
- **Moving or deleted bases:** updates, merges, retargeting, rebases or deletion can change comparisons and invalidate analysis. Leave main and frozen refs untouched, never merge, and reject all drift even if a file appears equivalent. Do not use GitHub's simulated merge ref as the analysis head.
- **Context contamination:** do not stack cases or publish tests/answers into analyzed changes. Shared anchor files are not part of the case diff; do not claim repository-wide findings were evaluated. Resolve unrelated filenames/workflows before publication.
- **Leaking control labels:** keep identical neutral publication conventions for defective and clean cases. Internal manifests distinguish them; provider inputs must not. Public synthetic code can still become training/development exposure, so record publication dates and avoid tuning on results.
- **Workflow/bot execution:** inspect existing automation before pushing. Do not add Actions, builds, package scripts, external scanner configs, AI bots or secrets. Stop for approval if existing automation would trigger paid/external evaluation or execute unsafe fixture code.
- **Rule/context asymmetry:** no Semgrep rules are added or tuned. Verify eventual parser/rule coverage only under separately approved scans. AI diff versus Semgrep full-source context remains a disclosed workflow difference; equivalent AI diff bytes/limits and fixed revisions are required.
- **Historical metadata:** current saved AI rows do not prove immutable input identity. Plan the external input/revision evidence capture before evaluations; the combined dashboard is not a benchmark sampling frame. Publication itself does not solve this gap.
- **Ground truth:** labels are proposed, approvals Pending, and PY-01 is development-exposed. Medium/High/Low are contextual judgments, not measured production impact. Retain fresh-14 primary and all-15 pilot-inclusive reporting.

Approval needed next: final human decisions and explicit authorization to create/push the 28 planned refs and 14 draft PRs with frozen source bytes. No installation, repository-setting change, private application publication, scans, AI calls, or merges are included. This plan grants no execution permission.

## Step 14.5B completion

The eleven remaining cases were explicitly authorized and published once each, with no retries or failures. No additional branches or PRs are needed. See verification/publication_batch_2.md and verification/publication_registry.md. Only new synthetic-case commits were made in the benchmark repository; the private Capstone repository was not committed or pushed.
