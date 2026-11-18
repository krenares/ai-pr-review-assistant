# Published benchmark registry

Dataset: `owner-reviewed-published-v1`. All 15 cases have actual PR URLs and immutable revision identifiers in cases.json. Fourteen new cases are verified open drafts; the existing development pilot remains open with its prior non-draft status preserved. All ground-truth labels/assumptions are project-owner approved, not independently expert-validated.

| Case | Language | Actual PR | Status |
| --- | --- | --- | --- |
| PY-01 | Python | [PR #1](https://github.com/krenares/ai-pr-review-test-cases/pull/1) | Existing open pilot; preserved (not draft) |
| PY-02 | Python | [PR #2](https://github.com/krenares/ai-pr-review-test-cases/pull/2) | Open draft; verified |
| PY-03 | Python | [PR #5](https://github.com/krenares/ai-pr-review-test-cases/pull/5) | Open draft; verified |
| JS-01 | JavaScript | [PR #6](https://github.com/krenares/ai-pr-review-test-cases/pull/6) | Open draft; verified |
| JS-02 | JavaScript | [PR #7](https://github.com/krenares/ai-pr-review-test-cases/pull/7) | Open draft; verified |
| JS-03 | JavaScript | [PR #8](https://github.com/krenares/ai-pr-review-test-cases/pull/8) | Open draft; verified |
| TS-01 | TypeScript | [PR #9](https://github.com/krenares/ai-pr-review-test-cases/pull/9) | Open draft; verified |
| TS-02 | TypeScript | [PR #10](https://github.com/krenares/ai-pr-review-test-cases/pull/10) | Open draft; verified |
| TS-03 | TypeScript | [PR #4](https://github.com/krenares/ai-pr-review-test-cases/pull/4) | Open draft; verified |
| JAVA-01 | Java | [PR #11](https://github.com/krenares/ai-pr-review-test-cases/pull/11) | Open draft; verified |
| JAVA-02 | Java | [PR #12](https://github.com/krenares/ai-pr-review-test-cases/pull/12) | Open draft; verified |
| JAVA-03 | Java | [PR #13](https://github.com/krenares/ai-pr-review-test-cases/pull/13) | Open draft; verified |
| CS-01 | C# | [PR #14](https://github.com/krenares/ai-pr-review-test-cases/pull/14) | Open draft; verified |
| CS-02 | C# | [PR #3](https://github.com/krenares/ai-pr-review-test-cases/pull/3) | Open draft; verified |
| CS-03 | C# | [PR #15](https://github.com/krenares/ai-pr-review-test-cases/pull/15) | Open draft; verified |

See [batch 1](publication_batch_1.md) and [batch 2](publication_batch_2.md) for full refs/SHAs and [cases.json](../cases.json) for source/diff/patch hashes. Branch names and URL numbers are not revision locks: compare exact recorded head/base/merge-base SHAs and input hashes immediately before any separately approved evaluation. Do not use current PR URLs alone or latest-completed history selection as evidence of equivalent immutable inputs. No analyzer run is authorized by this registry.
