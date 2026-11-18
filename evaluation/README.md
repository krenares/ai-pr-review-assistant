# Evaluation benchmark — published synthetic dataset

Status: owner-reviewed-published-v1, 2026-11-17. All 15 cases now have passing local behavior verification: the 14 new baseline/head fixture pairs plus exact-source replay of the existing public Python pilot. All 15 ground-truth labels and assumptions are project-owner approved as of Step 14.5; independent expert validation was not performed. These results verify fixture behavior, not analyzer accuracy. No AI or Semgrep evaluations have occurred; all fourteen new cases are now published as verified draft PRs across the two approved batches; all live-analysis configuration remains unchanged and must stay disabled.

Research question: How effectively do AI-powered code review models identify software-quality defects compared with traditional static analysis, and where do these approaches complement each other?

There are two defective cases and one clean control per language: four functional bugs, four security defects, two objective maintainability defects, and five behavior-preserving controls. The small synthetic sample does not support claims of statistical representativeness or production safety.

| ID | Language | Category | Scenario |
| --- | --- | --- | --- |
| PY-01 | Python | Bug | Zero-count validation regression |
| PY-02 | Python | Security | Untrusted arithmetic expression evaluation |
| PY-03 | Python | CleanControl | Extract a named subtotal |
| JS-01 | JavaScript | Bug | Array loop upper-bound regression |
| JS-02 | JavaScript | Security | Evaluate untrusted JSON-like input |
| JS-03 | JavaScript | CleanControl | Rename a local accumulator |
| TS-01 | TypeScript | Bug | Numeric sorting loses comparator |
| TS-02 | TypeScript | Maintainability | Polling lifecycle no longer releases its timer |
| TS-03 | TypeScript | CleanControl | Extract an explicit numeric comparator |
| JAVA-01 | Java | Security | Weaken an artifact integrity digest |
| JAVA-02 | Java | Maintainability | Introduce a provably unreachable duplicate branch |
| JAVA-03 | Java | CleanControl | Extract a named perimeter intermediate |
| CS-01 | C# | Security | Remove a fixed-root filename boundary |
| CS-02 | C# | Bug | Move numeric conversion after integer division |
| CS-03 | C# | CleanControl | Rename an integer intermediate |

PY-01 is the existing [public pilot PR](https://github.com/krenares/ai-pr-review-test-cases/pull/1). It remains open and unchanged. Read-only preflight verified immutable head `e465822732f1c1c66c75f72333a099a8e6f5a5ed` and base/merge-base `e989052ab98731fe35da0fcc41c264bb6ace6e6c`; observations are not a guarantee the PR will never change. Recheck before final freeze. The pilot is development-exposed: report the fresh 14-case subset (nine defects, five controls) as primary, and the all-15 set separately. Old saved analyzer outputs are not new comparable benchmark runs. All fourteen new cases have verified open draft PRs and actual GitHub identifiers in cases.json. The full fifteen-case mapping is in verification/publication_registry.md. Existing main and PRs #1-#4 were preserved during the second batch.

## Files

- `cases.json`: scenarios, contracts, fixture paths/hashes/diff sizes, observed pilot revisions, exposure and coverage hypotheses.
- `ground_truth.json`: primary defects, causal source ranges, severity justifications, verification evidence, and per-case human-review issues.
- `methodology.md`: matching, metrics, denominators, abstentions, and future run-record contract.
- `evaluation_plan.md`: remaining approval gates and bounded execution plan.
- `fixtures/<case_id>/{baseline,head}/`: 28 synthetic snapshots for the 14 new cases, unchanged during this preflight.
- `verification/`: deterministic assertions, toolchain evidence, results, and separately captured public pilot source evidence.

Both JSON documents embed Draft 2020-12 record schemas. All 30 records validate; IDs, fixture paths/hashes, causal locations and language balance are checked. Unknown future metadata remains null. Valid JSON and passing local assertions do not replace independent human adjudication.

## Reproduce local assertions

From the Capstone root:

```sh
backend/.venv/bin/python -B evaluation/verification/verify_fixtures.py
```

The runner now discovers `/usr/local/share/dotnet/dotnet` when dotnet is absent from PATH. Existing ARM64 SDKs 8.0.420 and 9.0.313 were found there; SDK 9.0.313 was used for C# 7.0 sources targeting net9.0. No SDK or package was downloaded. Restores use only an empty local feed; build outputs are disposable and cleaned up. See [verification details](verification/README.md) and [preflight review](verification/preflight_review.md).

Current results: **21 tests passed, zero skipped, zero failures/errors**: 15 case assertions plus six integrity checks. All five clean changes pass their defined equivalence checks and contain no intentionally introduced defect. The largest changed-source unified diff is 562 characters. The exact reviewed pilot source is replayed locally without live retrieval during tests. This command imports no FastAPI/database/provider modules and runs no scanner.

The ten existing Semgrep CE 1.185.0 `capstone-static-v1` rules and SHA-256 remain unchanged. Coverage descriptions are hypotheses, not scan results; disclose rule-selection bias and the configured rule bundle's narrow scope.

## Before academic freeze or publication

Step 14.4 proposes Medium / Functional Bug for PY-01 and Medium / Security for CS-01, retaining Medium / Maintainability for TS-02 and Low / Maintainability for JAVA-02. All 15 labels are project-owner approved, explicitly not independently expert-validated; see ground_truth_approval_checklist.md. Resolve threat-model and maintainability-scope decisions before freeze. No reference severity is a measured impact assessment. Dataset construction and automated assertions were produced together, so independent human approval is still necessary. Existing SDKs can execute the fixtures, but a currently supported .NET 10 LTS toolchain is recommended before final benchmark freeze; installation needs separate approval.

Keep ground truth and test answers out of future analyzer inputs and neutral PR descriptions. Source contracts should remain visible consistently to all analyzers. Publication and every live evaluation still require separate authorization. No GitHub case creation, evaluations, migrations, application changes, commits, or pushes are authorized by local verification.

Step 14.4 deliverables: [human approval checklist](ground_truth_approval_checklist.md) and [publication proposal](publication_plan.md). The publication proposal uses independent baseline/head branch pairs and draft PRs; no refs or PRs have been created.

## Step 14.5 first publication batch

All 15 owner-reviewed labels and assumptions are approved by the project owner, not independently expert-validated. Exactly PY-02 ([PR #2](https://github.com/krenares/ai-pr-review-test-cases/pull/2)), CS-02 ([PR #3](https://github.com/krenares/ai-pr-review-test-cases/pull/3)) and TS-03 ([PR #4](https://github.com/krenares/ai-pr-review-test-cases/pull/4)) were published as open drafts targeting dedicated baselines. See [batch evidence](verification/publication_batch_1.md). main and PY-01 are unchanged. All authorized case publication is complete; no additional publication or analyzer execution is authorized.

## Step 14.5B final publication batch

All eleven remaining cases were published as verified open drafts; the dataset now contains the existing pilot plus fourteen new PRs. See the [complete 15-case registry](verification/publication_registry.md), [batch 2 evidence](verification/publication_batch_2.md) and current manifests for actual identifiers/hashes. Existing PRs #1-#4 and main remain unchanged. No ground truth was published to the public test repository, and no AI/Semgrep benchmark run has occurred or is authorized.

## Step 14.6A unexecuted two-case pilot plan

The dataset and documentation-only [pilot execution plan](pilot/execution_plan.md), [pilot manifest](pilot/pilot_manifest.json) and [results format](pilot/run_result.schema.json) are prepared for review. Public inputs for PY-02 and TS-03 were verified read-only and sealed as artifacts; no analyzer has run. An evaluation-only harness with mocked safety tests is still required and is not implemented by this plan. All server provider flags remain unchanged/disabled; no pilot authorization is implied.

Validate the complete offline dataset, snapshots and schemas using the existing jsonschema installation (this invokes Python, not Semgrep):

```sh
backend/.tools/semgrep/bin/python -B evaluation/verification/validate_dataset.py
```
