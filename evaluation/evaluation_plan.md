# Implementation and execution plan

Preflight status: all 15 local case assertions pass, including existing C# toolchain execution and immutable-source pilot replay. No toolchain installation was needed. All labels/assumptions are now project-owner approved; independent expert validation was not performed. Only the three batch-1 draft PRs were authorized/published; no additional publication or analyzer execution is authorized.

## Gate 1 — Approve this specification

Review all 15 case IDs: PY-01, PY-02, PY-03, JS-01, JS-02, JS-03, TS-01, TS-02, TS-03, JAVA-01, JAVA-02, JAVA-03, CS-01, CS-02, CS-03. Confirm threat models, objective contracts, reference severities, pilot exclusion, and scoring rules before implementation. ground_truth.json records passing local assertions for all cases and explicit project-owner review and the lack of independent expert validation. Local evidence is not an analyzer performance score.

## Gate 2 — Implement and verify fixtures (locally implemented; remaining checks pending)

Create minimal synthetic baseline/head code and separate independent tests. Use one changed source file per case, target complete diffs under 3,000 characters and source files under the existing scanner bound. Include required public contracts in source documentation at both revisions so analyzers need not invent requirements. Keep the ten frozen Semgrep rules and their recorded hash unchanged. Do not tune cases after observing analyzer success. Rule-aligned examples must remain labeled as design bias rather than representative general static-analysis capability.

Pin Python, Node/TypeScript, JDK, and .NET compiler versions available for the future experiment. Existing Python, Node/TypeScript, and Java toolchains were used in Step 14.2; no software was installed. A later standard-location inspection found ARM64 SDKs 8.0.420 and 9.0.313 at /usr/local/share/dotnet; all C# assertions now compile and pass using SDK 9.0.313 and net9.0. The runner discovers this existing host directly. No SDK was installed. For a supported final environment, recommend an approved .NET 10 LTS ARM64 SDK installation before freezing toolchain versions. Use classic Java/C# syntax and basic JS/TS; the application has verified a limited C# parser/rule scope, not universal support for modern C#/.NET features. Compile/type-check both revisions and run boundary/differential tests independently. Security tests use only inert, in-memory effects and path computations. No repository code execution occurs inside the application scanner; independent fixture tests are a separate, reviewed evaluation activity.

PY-01's read-only inspection and replay confirm ValueError at baseline and ZeroDivisionError at head. Both reject zero; Step 14.4 now proposes Medium / Functional Bug, now project-owner approved as a reference label, not independently expert-validated. CS-01 similarly proposes Medium / Security under its documented threat model. Immutable observed pilot revisions and exact source ranges are recorded; three new cases now have verified draft PR revisions; eleven remain unpublished. A second reviewer is recommended for stronger validation; no independent expert review is claimed.

## Gate 3 — Publish only with separate authorization

Obtain approval before new directories outside Capstone or public GitHub publication. Use neutral PR titles/descriptions and no expected-defect labels or ground-truth/test answers. Do not modify or merge the existing pilot PR. Prepare separate branch pairs per new case so changes are isolated. Freeze head and comparison baseline/merge-base SHAs. Future manifest PR URLs and SHAs must be real and verified; current null values are intentional.

## Gate 4 — Reproducibility and safe execution readiness

Implement a small external evaluation ledger/capture mechanism only after approval. Existing mutable fetch endpoints and incomplete stored AI metadata are insufficient by themselves for strict reproducibility. Prefer approved capture/replay of the same public diff; otherwise verify repository/head/baseline and the actual per-provider selected diff hashes before and after each request and reject drift. Do not claim equivalence from matching PR URLs alone. Preserve static head/baseline findings without inferring novel defects from set subtraction alone.

Proposed uniform AI input policy: max one changed file, max 3,000 diff characters, no truncation permitted for scored cases, 30-second provider timeout, zero retries, one concurrent request and existing cooldown. Keep the PR small enough for all providers. Proposed generation caps: OpenAI 3,000 output tokens; Anthropic 3,000 output tokens with existing disabled thinking; Gemini 3,000 combined generation tokens with existing LOW thinking. These are recommendations for separately approved evaluation processes, not configuration changes. They differ from some current defaults (OpenAI input defaults are larger; Claude output default is 1,500). Do not assume active configuration from source defaults or inspect credential files to infer it. Verify effective nonsecret settings before each approved batch. All automatic analysis stays disabled; enable only the specifically approved provider/process and restore disabled afterward. No fallbacks or automatic continuation after truncation.

Pin Semgrep CE 1.185.0 and capstone-static-v1 hash from cases.json. Use only local rules and current bounded immutable source retrieval, minimal secret-free scanner environment, timeouts, cleanup, no telemetry/cloud rules. Static checks require separate scan approval. Validate parser support with approved local preflights; unsupported features are exclusions with availability reporting, not clean results. Do not expand rules to improve benchmark scores.

## Gate 5 — Execute approved bounded runs

One full first-pass design entails 15 cases × 3 AI providers = **45 future AI requests**, plus **15 static-analysis requests**. A static request can execute Semgrep separately at head and baseline (up to 30 subprocess invocations total), without being two paid model requests. The fresh 14-case subset alone requires 42 AI requests and 14 static requests. A pilot rerun under frozen conditions is needed for the all-15 table; old saved outputs are not new comparable runs. A repeatability extension of three runs per AI/case would require 135 AI requests total, not an authorized default. Avoid that expense unless budget and approvals permit.

Execution order should be predeclared and randomized/interleaved across providers to reduce time/order bias, respecting a single-worker concurrency guard/cooldown and explicit approvals. Request exact model/limits/case allowlist and a maximum request count in each approval. Record every attempt, including HTTP failures; no retries unless separately approved and separately identified. The current design authorizes zero requests. An opt-in benchmark batch cannot be implemented as an uncontrolled retry loop. Static runs and AI requests remain independent; no findings from one are fed into another.

No numerical cost estimate is justified yet: official prices at execution time and trustworthy token accounting are needed. Use per-request caps to bound usage, a separately approved monetary ceiling, and stop at that ceiling or the approved request count. Do not double-count Gemini thinking. Keep all live-analysis flags disabled before/after execution; never log secrets.

## Gate 6 — Score and report

Adjudicate blinded findings using methodology.md and immutable ground truth. Report separate baseline/head findings, explicit missing/error/partial outcomes, matched defect IDs, duplicates, and unsupported claims. Never choose the best later completed run. Present per-analyzer detection precision/recall/F1, control-case false-positive rate, severity/location availability and agreement, explanation/fix rubrics, coverage/availability, duration, and reliable usage/cost only. Keep primary fresh-14 and exposed-pilot/all-15 tables distinct. Report complementary successes using reference defect IDs, not model agreement or summed finding counts. With 15 synthetic cases, observations are descriptive; acknowledge small sample, constructed contexts, API model drift, rule-selection bias, and prompt/context asymmetry.

Fixture verification evidence has been collected under Step 14.2 authorization. No GitHub publication, analyzer evaluation, migrations, or application changes begin until the user reviews the local results and authorizes the relevant next gate.

## Step 14.4 review documents

Use [ground_truth_approval_checklist.md](ground_truth_approval_checklist.md) for the 15 pending decisions and [publication_plan.md](publication_plan.md) for the 14 independent base/head pairs, neutral draft PRs, canonical/source hashes, actual future PR mapping and drift checks. Owner approval is recorded in Step 14.5; it is not independent expert review or permission to publish additional cases.

## Step 14.5 batch execution status

All 15 labels/assumptions are project-owner approved, not independently expert-validated. Exactly PY-02, CS-02 and TS-03 are now published as draft PRs; see verification/publication_batch_1.md. The other eleven new cases remain unpublished and unauthorized. Existing proposals for broader publication/evaluation do not authorize execution. No AI/scanner runs occurred.

## Step 14.5B publication complete

The eleven remaining case publications were separately authorized and completed. All 15 case-to-PR mappings are real and verified; see verification/publication_registry.md. Existing main and PRs #1-#4 remain unchanged. This supersedes earlier batch-only publication limits as a historical execution record, not as permission for more actions. No benchmark runs have been authorized or started. Input-capture/revision guards and final provider/toolchain settings still need review before a bounded execution approval.
