# Reproducible two-case evaluation harness — Step 14.6B

**Offline implementation and mocked verification only. No live pilot approval exists.** The frozen dataset/ground truth, production services, PostgreSQL, PRs and Semgrep rules are unchanged. Inputs are bound to dataset commit `8cbf94135099cf8c8e10115bc425068405936ffd`. The only planned cases are PY-02/PR #2 and TS-03/PR #4.

## Safe commands now

From the Capstone root:

```sh
backend/.venv/bin/python -B evaluation/pilot/run.py
backend/.venv/bin/python -B evaluation/pilot/run.py --authorization-template
backend/.venv/bin/python -B evaluation/pilot/run.py --inspect-state
PYTHON_DOTENV_DISABLED=1 backend/.venv/bin/python -B -m unittest discover -s evaluation/pilot/tests -v
backend/.venv/bin/python -B evaluation/pilot/tests/run_app_regressions.py
backend/.tools/semgrep/bin/python -B evaluation/verification/validate_dataset.py
```

The default command validates local artifacts against the frozen Git commit and validates its versioned planning summary against dry_run_summary.schema.json; it does not reserve jobs, read credentials, fetch GitHub, invoke an SDK request, run Semgrep or write PostgreSQL. The authorization template is deliberately invalid (empty acknowledgment, no expiry/budget/pricing, empty returned-model allowlists, confirmations false). It contains configuration identifiers only. It is not approval and cannot enable execution. `--inspect-state` is read-only and never resumes jobs. The schema validator uses the existing isolated Python/jsonschema installation; it does not invoke Semgrep. No new dependency is required.

The backend regression entry point disables dotenv for its test process, blocks real TCP and subprocess execution, and explicitly skips four tests that actually run Semgrep. All other backend tests, including mocked scanner/retrieval/storage tests with isolated SQLite, still run. This does not alter any application server environment or existing PostgreSQL records.

## Architecture

- [core.py](harness/core.py): read/verify frozen local artifacts and production service files against Git; strict explicit approval checks; monetary holds; atomic/fsynced ledger and nonblocking file lock.
- [adapters.py](harness/adapters.py): reuse the existing official SDK services through a checked HTTP transport. Verify actual outgoing model, limits, source payload, instruction, output-schema shape, destination and no tools; capture digests and safe numeric usage. Reuse StaticAnalysisService/SemgrepAnalyzer with a complete-source adapter and counted head/baseline invocations.
- [runner.py](harness/runner.py): serial independent jobs, four bounded revision checks, 15-second cooldown, 600-second overall watchdog, normalized results and stop-on-error behavior.
- [validate_record.py](harness/validate_record.py): validate each result against the unchanged frozen run_result.schema.json using the existing isolated jsonschema runtime.
- [run.py](run.py): dry-run CLI; only an explicit execute flag plus a complete valid authorization artifact can select live mode.

No FastAPI main, persistence service, database engine or frontend module is imported by the harness. It cannot write analysis history. The web application's global enable flags must remain false. Only the explicitly approved single-provider settings object is enabled inside an isolated execution process; the CLI never edits dotenv or server flags.

## Frozen input and revision proof

The loader verifies byte equality with the recorded dataset commit before trusting any manifest paths. Case/PR identity, expected head/base/merge-base SHAs, source SHA-256, Git blob SHA-1 identity, patch SHA-256, prepared payload, instruction, output schema and local rules are cross-checked. Mutable GitHub data is never used as analyzer input. `FrozenSource` supplies full source, not patches, to head/baseline scans; scanner invocation checks verify the actual source digest again.

At the SDK transport boundary the exact semantic payload and instruction must match the sealed input bytes; an approved fixed request envelope and 20,000-byte wire limit reject extra context, alternate model, tools, continuation or altered output cap before dispatch. Evidence records provider body SHA-256, shared payload SHA-256, instruction SHA-256 and provider-specific output schema SHA-256, without headers, query strings or body text. Different SDK wire schema representations are recorded separately; the shared semantic schema and local Pydantic validation remain fixed. Native Gemini serialization currently uses a snake-case thinking_level inside thinkingConfig; both known LOW encodings are checked, without changing production code.

For a future authorized run only, two metadata GETs precede all jobs and two follow them. Public GitHub checks must match the frozen revisions, draft/open status and one changed file. They never refetch source or fall back to live branch diffs. Any drift blocks/stops the run. No GitHub requests are made by dry-run or unit tests.

## Authorization protocol (future approval required)

After a separate explicit user decision, an operator records a private JSON approval under `evaluation/.runs/`, outside Git. The file must be mode 0600 and include exactly the keys emitted by `--authorization-template`:

- acknowledgment must equal the exact ACK constant in core.py, together with a real approval_id and timezone-aware expiry no more than 24 hours ahead;
- exact dataset commit, pilot-manifest hash, complete harness/entry-point hash, the two case IDs, four analyzers, requested model IDs, actual installed SDK/engine versions and a nonempty exact returned-model allowlist per provider;
- unchanged limits: one file, 3,000 diff characters, 3,000 output/generation tokens, 30 seconds, zero retries, single concurrency and 15-second cooldown;
- maximum slots: OpenAI 2, Anthropic 2, Gemini 2, Semgrep 2; no fallback, extra model, third case or extra attempt;
- explicit model_access_confirmed and billing_bound_confirmed, a positive dollar ceiling, and dated verified official pricing for each requested model (within 24 hours, credential-free HTTPS official URL, maximum input/output dollar rates per million, conservative 20,000 input-token billing bound).

Every pricing entry uses fields `source`, `verified_at_utc`, `verified`, `model`, `maximum_input_tokens`, `maximum_input_usd_per_million`, `maximum_output_usd_per_million`. Decimal money values are strings, not floating-point budget counters. Rates must cover the most expensive applicable cache-write/reasoning tiers. The six conservative holds must fit the approved ceiling before any provider request. Unknown, stale, zero, invalid or unconfirmed pricing/model settings block execution. Current model access, accepted returned versions, billing credits and prices have NOT been verified by this task. Test prices/approvals are synthetic only and cannot be cited as pricing evidence.

The approval artifact is an operator attestation of a separately granted user approval, not a cryptographic signature or independent expert review. Possession of source-code access can defeat local controls; this is an honest-operator safety boundary, not a hostile-user sandbox. No valid live approval artifact was generated. Do not fabricate confirmations to bypass the gate. A live invocation will additionally require already configured process environment credentials; the harness does not open backend/.env. It verifies nonempty configuration without printing values, only after authorization. Missing credentials prevent revision checks and job reservations.

There is deliberately no reset, retry, continue, force or arbitrary-output-directory CLI. Future execution uses the fixed local campaign ledger; changing --run-id or the approval file cannot replay a reserved/completed slot. No live command should be issued until the exact approval/model/pricing scope has been reviewed.

## Durable consumption and spend safeguards

`evaluation/.runs/pilot-1/` is the fixed ignored live storage location. Its directory is 0700; JSON/lock files are 0600. A process-wide nonblocking flock covers the run. Each case/analyzer has one durable reservation. Reserved monetary holds and attempt counters are atomically written and fsynced before network dispatch or scanner invocation. A successful request never refunds/recycles its conservative hold. At most six physical provider requests, two static jobs/four scan invocations and four GitHub GETs are permitted. Native SDK retries remain zero (Gemini one total attempt); a second actual transport dispatch is also independently rejected.

A crash between reservation, dispatch, response, result writing and ledger completion blocks replay. Reserved/dispatching work is treated as uncertain by --inspect-state. Timeouts, malformed JSON, provider errors, missing/inconsistent usage, model mismatch, parser failure, schema/storage failure or budget mismatch halt further jobs. Known failures may still be billed; unknown usage/cost stays null, never zero. Completed valid empty findings, usable partial analysis and total failure remain distinct statuses. Unscanned/parser-failed input is not a clean result.

The local spending ceiling is a conservative reservation/check, not a provider-side billing cap or guarantee about taxes, hidden fees or provider accounting. A confirmed conservative bound is necessary before execution; after a response, excess/inconsistent usage stops the pilot, but cannot undo a provider charge already incurred. This residual financial risk and a sufficiently conservative ceiling require explicit approval.

## Planning and attempt output contracts

The CLI dry-run is a planning summary, not an analyzer attempt. Its `schema_version=1.0`, `record_type=planning_summary`, and `execution_status=not_executed` are validated against [dry_run_summary.schema.json](dry_run_summary.schema.json) before output. The eight jobs are planned only; requests, scans, reservations and reserved spend are explicitly zero, and live_ready remains false. It writes no result files or ledger. No findings, token usage, costs or timings are fabricated.

Actual attempted jobs continue to validate against the unchanged frozen [run_result.schema.json](run_result.schema.json). A completed review with empty findings, partial coverage and failed/incomplete output remain distinct. These contracts intentionally reject each other's records. The previous audit incorrectly applied the attempt schema to a planning summary; its missing-field errors did not indicate malformed attempt records. The missing dedicated planning validation is now resolved.

## Result artifacts and provenance

- `ledger.json`: authorization/manifest binding, reserved holds, dispatch counters and halted state.
- `run-configuration.json`: frozen dataset/harness/configuration identifiers, approved models/limits/budget, SDK versions and explicit lack of expert validation; no keys or raw approval secrets.
- `preflight-revisions.json`, `postflight-revisions.json`: scoped remote identity observations after approved execution only.
- `<case>--<analyzer>.dispatch.json`: actual outgoing semantic/body/schema digest evidence for AI, without body/headers/key values.
- `<case>--<analyzer>.result.json`: one unchanged-schema result per attempted job; no computed evaluation metrics.
- `<case>--<analyzer>.raw-findings.json`: safe structured pre-filter AI review, or normalized scanner findings with head/baseline provenance. No full provider response, hidden reasoning text, original source dump or credential-bearing diagnostics is retained. Partial head findings survive a later baseline failure but remain explicitly incomplete.
- `run-summary.json`: only written after all eight jobs and postflight checks succeed.

Primary findings measure the application service output. The separate pre-filter artifact preserves valid findings discarded by production postprocessing for later offline adjudication; this prevents silently erasing hallucinated/out-of-scope findings from review. Unsafe/credential-like output is withheld entirely, including raw artifacts. Diff positions and source lines are kept distinct, and unknown recommendations/locations/cost remain null. Gemini output tokens include thinking plus response; do not add thinking twice. Anthropic cache categories and OpenAI reasoning counts are captured numerically where supplied.

## Recovery and academic limitations

Do not delete, edit, reset or copy the live ledger to circumvent a failure. Inspect state read-only, retain all artifacts privately and report which slots were reserved/dispatched/completed. An ambiguous request consumes its slot and hold even without a usable result. Reconcile with provider billing/request IDs only through separately authorized investigation. A replacement experiment requires a new explicit decision and reviewed campaign design; this CLI will not silently resume or create another campaign. Local fsync/permissions protect normal crashes, not disk loss, restored old copies or deliberate operator deletion. Provider-side exactly-once billing cannot be guaranteed without supported idempotency.

Ground truth never enters analyzer inputs and is not used for automatic scoring. Manually adjudicate raw and service-output findings as separate surfaces using methodology.md. Partial/error runs are unassessed, not TN or fabricated FN; finding counts do not measure quality. Fixed snapshots do not make probabilistic models deterministic. Requested aliases can drift; returned identifiers do not prove immutable weights. Different providers' reasoning/token semantics and static full-file versus AI diff context limit fairness. The ten local Semgrep rules are not representative of static analysis generally. The two-case pilot is a harness smoke experiment, not a model ranking. Project-owner labels are not independently expert-validated.

Before first live approval: review this code/tests, confirm exact current model access and returned IDs without a paid test, verify current pricing/billing assumptions and SDK/toolchain versions, set a conservative explicit monetary ceiling, choose the secure credential-export process, and approve the bounded six-request/two-static-job scope separately. All flags remain disabled and no live pilot has occurred.

## Offline verification status

The complete harness suite has 54 passing tests, including five planning-contract regressions. All 217 backend tests pass with zero skips, including four embedded local synthetic Semgrep integration tests (no benchmark scans). All 69 frontend tests, TypeScript checks and production build pass. The offline dataset validator, schema-validated default planning summary and state inspection pass. No live ledger or valid authorization was created. No provider/GitHub request or benchmark scan was made. These counts are software-test outcomes, not benchmark accuracy results. See [readiness_audit.md](readiness_audit.md) for scope, pricing evidence and remaining live prerequisites.

## Step 14.7A — selected remaining batches

The same CLI now accepts `--batch remaining-1` through `remaining-6`, one at a time and dry-run by default. See [batch operating instructions](../batches/README.txt). The profile reuses the existing runner, provider transport gates and scanner adapter, adds sealed local source replays and a single durable cross-batch campaign journal, and uses new v2 result/planning schemas. The original pilot schemas, completed private evidence and `pilot-1` ledger are not rewritten or reset. Every batch needs its own explicit authorization and readiness audit; no remaining case has been authorized or executed by this implementation.
