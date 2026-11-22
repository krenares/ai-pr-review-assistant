CONTROLLED REMAINING BENCHMARK BATCHES — OFFLINE IMPLEMENTATION

This is a profile of the existing evaluation runner, not a separate provider execution path. Implementation and mocked tests do not authorize any batch, provider request, scanner run or budget reservation. Existing pilot-1 evidence and v1 result/schema semantics remain unchanged. The new profile uses explicit v2 planning/attempt contracts and a separate remaining-v1 campaign journal.

Batch selection (one command selects one batch only):
 remaining-1: JS-01, JS-03
 remaining-2: CS-02, CS-03
 remaining-3: JAVA-01, JAVA-03
 remaining-4: JS-02, PY-03
 remaining-5: TS-01, TS-02
 remaining-6: CS-01, JAVA-02

Safe commands now, from the project root:
 backend/.venv/bin/python -B evaluation/pilot/run.py --batch remaining-1
 backend/.venv/bin/python -B evaluation/pilot/run.py --batch remaining-1 --authorization-template
 backend/.venv/bin/python -B evaluation/pilot/run.py --batch remaining-1 --inspect-state
 PYTHON_DOTENV_DISABLED=1 backend/.venv/bin/python -B -m unittest discover -s evaluation/pilot/tests -v
 PYTHON_DOTENV_DISABLED=1 backend/.venv/bin/python -B -m unittest discover -s evaluation/scoring -v

Default commands are dry-run. There is no all-batches switch, arbitrary case selection, campaign-output override, reset, resume or retry command. Dry-run validates local artifacts and its v2 summary schema without importing the production app, loading dotenv, reading credentials, making network requests, scanning or creating a campaign directory/ledger. The output is planning evidence only, not successful analysis.

Frozen inputs and schemas
The case registry, ground truth, instructions, provider semantic output schema, source fixtures and production service implementations remain pinned to dataset commit 8cbf94135099cf8c8e10115bc425068405936ffd. The six-batch research plan is pinned independently to 3e01d1bd49013a3a089c863d05bce8b14f86c51f. sealed_manifest.json binds all twelve cases to recorded PR/head/base/merge-base identities, full-file source SHA-256, Git blob identities, canonical diff, exact published patch and deterministic snapshot/provider/static payload hashes. Git and Python hunk representations are accepted only when the selected reconstructed patch exactly matches the published patch hash. No arbitrary diff or truncated patch is used as full source. Descriptive PR title/author are intentionally omitted in local replay metadata; no live observation is invented. Analyzer context remains only repository, PR number and changed code; answers and ground-truth labels never enter it.

Each construction/revalidation checks the sealed data against the pinned originals. Each job checks every frozen source and the executable harness hash again before reservation/dispatch. Batch authorization binds the selected case pair and full revision/source/payload hash mapping, plan commit, batch/campaign manifests, requested and allowed returned models, installed SDKs, live-ready operator attestations, caps, fresh prices and expiry. A batch result has schema_version 2.0 and batch/campaign/harness hashes; the old v1 schema is not broadened. Historical pilot records continue to validate against the original schema and are never migrated.

Authorization preparation — future explicit approval required
--authorization-template prints deliberately invalid metadata: empty acknowledgment, no approval ID/expiry/budget/pricing, false readiness confirmations and empty returned-model lists. It is not permission. A complete JSON artifact must be stored in evaluation/.runs/ with mode 0600 and private parents. Populate a real separate user authorization for exactly one batch; max_spend_usd must be positive and no greater than the proposed $0.10 batch cap. Campaign policy permits at most $0.60 in total batch ceilings; these policy maxima do not grant authority to spend. Do not reuse the pilot's $1 authorization or its unused reservation capacity.

Use exactly the fields emitted by the template. The acknowledgment must equal BATCH_ACK in harness/batches.py. Dates must be timezone-aware: expiry must be within 24 hours; each official pricing verification timestamp must be within the preceding 24 hours, including at dispatch. model_access_confirmed and billing_bound_confirmed are operator/dashboard attestations, not claims of successful authentication or guaranteed invoices. An exact returned-model list is a forward-looking acceptance policy, not an invented returned ID. Actual access and returned versions are checked on the single authorized response. Unknown/unavailable account readiness or rates require stopping, not fabricated confirmations. Decimal-string rates must cover the highest applicable input/cache-write and output/thinking billing tiers for the pinned model and 20,000-token input assumption. Output generation is capped at 3,000 tokens. All six holds must fit the selected approved ceiling before execution. The harness is not a provider-side billing cap; usage checks after a response cannot undo incurred charges.

Mandatory readiness audit before each batch
Commit/review the executable implementation separately; pin its code and schema/manifest hashes. Obtain separate explicit approval for the exact selected batch, models/allowlists/SDK versions, prices, request/scan limits and monetary reservation ceiling. Verify current GitHub PR base/head/merge-base and immutable source/diff identities with the separately authorized bounded read-only preparation procedure. Existing source hashes originate from published immutable revisions; do not treat local reconstruction as a fresh GitHub observation. Fresh pre/post metadata checks during execution must match the frozen head/base and draft/open single-file scope; immutable revisions anchor the recorded merge-base/source evidence. Stop on any drift or failed readiness requirement. No live preparation is performed by this implementation task.

Preserve production flags false for OPENAI_ANALYSIS_ENABLED, ANTHROPIC_ANALYSIS_ENABLED and GEMINI_ANALYSIS_ENABLED. The standalone harness reads only already-configured process environment credentials after authorization, not backend/.env. A separately reviewed secure launcher may load configuration into that process without printing secrets, while keeping global flags false and not forwarding database credentials. Never start FastAPI or use application POST routes for the benchmark. Do not include credentials in shell arguments or output artifacts.

Future execution procedure — DO NOT RUN without separate approval
Only after all readiness checks and private authorization validation, the existing run.py --batch <one-id> --execute --authorization <private-file> invokes BatchRunner. It reuses the same official SDK services, bounded preparer, checked HTTP transport and scanner wrapper. Only one provider-specific settings object is enabled inside this isolated process; production flags and files are not edited. Each provider gets one request per case, no SDK or transport retry, no redirect/fallback/continuation, exact official hostname, one candidate, 30-second timeout and 15-second serial cooldown. Semgrep uses full frozen head/baseline sources, pinned CE 1.185.0 and local capstone-static-v1 rules, without target execution or remote configs.

Durable accounting and recovery
All batches share evaluation/.runs/remaining-v1/ledger.json and one nonblocking campaign lock. Per-batch artifacts are stored under remaining-v1/batches/remaining-N/. Directories are 0700, files 0600, ignored/untracked; unsafe existing permissions or orphaned results fail closed. A batch declaration is fsynced before its output directory is created. Case/provider keys are global and independent of run IDs. Monetary holds and dispatch counters are fsynced before physical requests/scans. The journal enforces at most 6 AI attempts, 2 static jobs/4 scanner invocations per batch, and at most 36 AI attempts, 12 static jobs/24 scans across the campaign. It reserves each declared batch ceiling toward a $0.60 total policy cap; actual consumed job holds never recycle. Runtime GitHub metadata checks are at most 4 per batch/24 campaign-wide; separately authorized readiness/source preparation is outside those counters.

Consumed/completed/failed/uncertain cases cannot be repeated under another run ID or authorization. Changing batch/source/schema/code configuration after campaign creation is rejected, except for the explicitly approved, narrowly pinned terminal-closure transition described below. A crash, malformed journal, missing ledger, uncertain start/dispatch, quota/auth/model error, timeout, missing/malformed usage, incomplete generation, hash drift or unsafe storage halts/blocks later batches. Unknown billed usage/cost stays null, not zero. Inspect read-only, retain evidence and reconcile uncertainty only under separate user direction. There is deliberately no automatic recovery, resume or migration command; the explicit terminal-closure command below neither resumes a batch nor migrates its evidence. Never delete/reset/recreate a ledger to obtain new slots. A later repair or replacement experiment needs a reviewed recovery design and explicit scope; the existing journal and uncertain holds must be preserved.

Evidence, privacy and offline scoring
Actual outgoing semantic/body/schema digests and actual returned identifiers are captured by the shared SDK transport; raw structured pre-filter and application-filtered findings remain separate. Static head and baseline findings/coverage retain their own revision provenance. Every attempted job validates against evaluation/batches/run_result.schema.json. Failed/partial outcomes are not empty successful reviews; adjudication is not automated. PostgreSQL/persistence modules and application routes are not imported. Use the generic evaluation/scoring scorer only after finalized human decisions, explicit expected reference IDs and complete result inventories; retain per-language/category and availability denominators. Keep raw results and detailed adjudications in private storage. Do not append batch cases to the frozen pilot summary, fill missing historical metrics or fabricate future scores. Sanitized reports can be prepared later under separate review.

Limitations
These controls cover normal operator mistakes/crashes, not deliberate source/ledger deletion, filesystem rollback, hostile local users or provider-side exactly-once billing. Fresh account permissions, actual returned model IDs, network behavior and quota availability remain live-response uncertainties. The new sealed replay metadata is deterministic but not a newly retrieved PR API response. Passing mocked tests does not authorize a real request or prove provider availability. Batch 1 requires its own readiness audit, fresh prices/remote identity evidence and explicit approval before execution.

Offline verification — November 20, 2026
84 harness tests passed (54 legacy plus 30 batch tests), including all six fully mocked batches, all five language labels, cross-batch accounting and failure/recovery guards. All 26 scoring/reproduction tests, 217 backend regressions, 69 frontend tests, TypeScript checks and production build passed. The backend suite's four real scanner regressions use embedded local synthetic strings, not benchmark scans. Dataset/schema/source/diff/rule hash checks passed; all eight historical v1 records remained valid and all 46 private pilot/evidence files were byte-unchanged. No real remaining campaign directory or approval artifact was created. This verification supports a separate readiness audit, not live execution authorization.


Explicit historical Batch 5 terminal closure (offline implementation; NOT approval)
The only supported recovery is an append-only incomplete_closed event for the
pinned remaining-5 interruption, followed by independently authorized remaining-6.
There is no resume, replay, retry, reset or generalized executable-drift bypass.
The original journal remains schema 2.0, with Batch 5 stored as started; read-only
inspection reports its distinct effective terminal state after verified closure.
Original attempt records, statuses, request hashes and holds are not rewritten.

The admission proof requires the historical executable hash
1abb184e1f3d7661cd6c44638c2bc030c2c4825df853045375d07049960a10cf,
completed Batches 1-4, exactly six consumed Batch 5 AI slots, five saved responses,
Gemini TS-02 still dispatching with its $0.02625 hold, and no Batch 5 Semgrep jobs.
Historical campaign holds must remain $0.35750 and declared ceilings $0.50.
Missing scans stay unassessed; unknown delivery, completion and billing stay unknown.
No unused or uncertain capacity is released by closure.

Future operator procedure -- requires SEPARATE explicit closure approval:
 1. Finish review/testing and pin the replacement executable hash before approval.
 2. Inspect existing protected evidence read-only. The following command emits an
    INVALID approval template only; it creates no artifact or reservation:
    backend/.venv/bin/python -B evaluation/pilot/run.py --batch remaining-5 --close-incomplete
 3. Only with explicit operator approval, privately prepare exactly that template
    under evaluation/.runs/ (0700 parents, 0600 file). Bind campaign/batch IDs,
    frozen manifests, original journal bytes, full historical evidence inventory,
    uncertain-job hash and historical/replacement executable hashes. Record a real
    operator, approval ID, reason, timezone-aware approval time and expiry no more
    than 24 hours later. Never fabricate approval. Required acknowledgment:
    I approve terminal incomplete closure of remaining-5 only; uncertain requests and reservations stay consumed; this grants no execution or spending authority.
 4. Validate dry-run only (no writes, requests, scans or reservations):
    backend/.venv/bin/python -B evaluation/pilot/run.py --batch remaining-5 --close-incomplete --closure-authorization <private-file>
 5. ONLY under separate explicit closure approval, add --apply-closure. This is
    incompatible with --execute, ordinary spending authorization and other batch
    selection. Implementation/testing authorization does not permit this action.

Publication acquires the existing nonblocking campaign lock, revalidates all
original bytes and approval expiry, writes/fsyncs a 0600 temporary event, and
atomically hard-links it without replacement to incomplete-closure.json. Directory
fsync protects publication and temporary-name removal. The event embeds an exact
historical journal snapshot and approved evidence hashes; ledger.json is not edited
by closure. Duplicate closure fails. Any unfinished .recovery-pending-* artifact
blocks admission, including crashes before/after publication. Retain these artifacts
for manual investigation; never auto-delete, overwrite or repair them to gain access.
Storage must support POSIX flock, same-directory hard links and directory fsync.

Later startup verifies the immutable event, approval at publication time, exact
historical inventory/content and unchanged job/hold entries. Approval expiry after
successful publication never reopens the terminal batch. Missing, malformed,
conflicting, tampered or permission-unsafe evidence fails closed. Executable drift
is accepted only for the exact pinned replacement hash and this historical closure.
Batches 1-5 cannot be dispatched, resumed or given new reservations. Batch 6 still
needs its own fresh hash-bound spending authorization, exact model/SDK allowlists,
pricing, frozen revisions, budget capacity and every existing preflight guard.
Closure grants no account, provider, scanner, network or spending authority.

The recovery path neither loads dotenv/credentials nor imports persistence APIs.
Private pilot evidence stays outside version control. Local malicious rewriting of
all code/evidence, filesystem rollback and provider-side exactly-once billing remain
outside the threat model; hashes are integrity bindings, not digital signatures.
Mocked tests use disposable private campaigns, not the historical ledger.
Run harness suites serially: dry-run inventory regressions observe the shared
evaluation/.runs scratch tree and must not overlap another test process writing it.

Reviewed replacement executable digest
Computed with harness.core.harness_hash() for this recovery implementation:
6e105daa6f15de1e22a2291aff2f25169b7efcee8534abd6e81881f8f6219301
This is a generated audit record, not a runtime allowlist or closure approval.
Future executable changes require a fresh computed binding and explicit approval.
