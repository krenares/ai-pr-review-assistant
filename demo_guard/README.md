# Durable demo review guard

This is separate from the frozen evaluation harness. It reuses its **patterns**
(create-only fsynced artifacts, exclusive locks, consumed reservations, exact-input
transport checks), not its campaign IDs, ledger, budgets, source fixtures or outputs.
No package import or default CLI command generates a review or opens a database.

## Architecture and safety contract

- `core.py`: validates the private plan and its `plan.sha256` sidecar, the registered ordered
  PR/provider slots, per-model prices and independent campaign holds/ceilings.
  Approval separately pins the exact plan, guard plus backend dependency hashes,
  installed SDK versions, pricing profile and expiry. Approval is checked again
  immediately before dispatch and each transport observation.
- `runner.py`: strictly serial, single-use orchestration; checks readiness, existing
  records, immutable source evidence and cooldown. It reserves before dispatch,
  validates native usage/model/complete structured output, and verifies persistence
  before continuing. Every error halts the campaign; there is no retry, resume,
  alternative run ID, refund, fallback or continuation path.
- `runtime.py`: a lazy real adapter. Before each attempt it verifies the original
  application's providers remain disabled, resolves the explicit supported model,
  validates constrained settings and checks PostgreSQL schema/identity in a
  read-only transaction. Duplicate checks cover all saved statuses for the same
  repository/PR/provider (including the historical Claude alias), regardless of model.
  A concurrent external client could race a duplicate check; exclusive operator use
  is required because the database deliberately has no new uniqueness constraint.
- GitHub source is read at the exact immutable base/head commits, source hashes and
  canonical diff are checked, and the provider input is built from the immutable
  comparison. Current PR pointers are rechecked before dispatch and persistence.
  No repository code is executed. Only the prepared changed-code payload is sent;
  private expectations, answer keys and benchmark data are never sent.
- Actual SDK HTTP bodies are inspected by an audited transport before its network
  delegate is invoked. Destination, model, instruction, payload hash, structured
  output profile, 3,000-token output cap, candidate count and reasoning mode must
  match. Wire input is bounded to 10,000 bytes as a conservative token reservation
  basis; this is not a provider-certified token count. Only one outbound generation
  request is permitted per slot, even if an SDK unexpectedly attempts another.
- Existing official SDK services and PostgreSQL persistence are reused unchanged.
  Per-object settings are opted in **only after separate execution approval**.
  Disabled process defaults are set before safe environment loading (so `.env` cannot
  opt the runner into global analysis); inherited enabled flags are rejected.
  No environment/live-analysis flag is ever enabled and no enabled HTTP worker is
  launched. Cleanup clears per-object settings and sets this runner process's three
  flags to false, then verifies the applicable disabled/isolation checks. A killed
  runner therefore cannot leave an enabled worker behind. It may leave an uncertain
  billed request; that slot and hold remain consumed forever.

## Durable storage and crash handling

The registry fixes each production plan location to its approved sibling
test-repository path. Copied plans cannot select an alternate production ledger. Approval also binds its
canonical `plan_path` and `ledger_directory`. The sole state location is next to the private plan:

```
execution.lock
execution-claim.json       # create-only campaign claim; prevents fresh run IDs
execution/
  receipts/<slot>.json     # independent immutable consumed-hold receipt
  000001.json ...          # ordered hash-chained, create-only events
```

Directories must be owner-only (0700), files 0600; symlinks are refused. The lock is
nonblocking/exclusive. Publication uses a private temporary file, file fsync,
create-only hard-link publication and directory fsync. It never overwrites history.
A pending file, inconsistent receipt, changed hash/permissions/plan/executable or
invalid transition fails closed. Failed publication is not silently repaired.

Events preserve start, reservation, dispatch intent, actual outgoing body/payload
hashes, provider observation, validated result, persisted review ID and completion
or halt. Native input/output/cache/thinking usage is retained where available (even when
approval expires while an already-dispatched request is in flight),
including observations preceding model/parse failures. Provider error bodies,
exception messages, headers, credentials and raw source payloads are not logged.

If the process is interrupted, inspect only. A reserved/dispatching/outgoing slot
is consumed/unresolved, not a zero-findings result. A DB write may have succeeded
before the saved-ID acknowledgement; never resend. A claim without a complete
journal also blocks replay. This version intentionally has **no recovery/resumption
or closure command**. Missing/corrupt evidence never releases money or request slots.
Hash chains detect drift but are not signatures against an adversary who controls
all files as the same OS user. Keep private evidence backed up; do not delete it.

## Offline commands (safe default)

From the Capstone root, with the existing backend environment:

```
PYTHON_DOTENV_DISABLED=1 backend/.venv/bin/python -B -m demo_guard --plan /absolute/private/plan.json
PYTHON_DOTENV_DISABLED=1 backend/.venv/bin/python -B -m demo_guard --plan /absolute/private/plan.json --inspect
PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend:backend/tests:. backend/.venv/bin/python -B -m unittest discover -s demo_guard/tests -q
```

Dry-run reads the plan, computes hashes/SDK metadata and prints zero consumption.
It does not load `.env`, initialize a runtime, contact GitHub/providers, touch
PostgreSQL, create a real lock/claim/ledger, or enable flags. Tests use isolated
synthetic plans, temporary ledgers and fake persistence. Five model wire profiles
are checked through the actual installed SDKs and mock HTTP transports; no real
credential or globally enabled flag is used.

## Separate authorization required

After a separate readiness/security review, the operator must explicitly approve
execution and supply a **private 0600 authorization file**, not generated by dry-run.
Original Campaign 1 field contract (historical and now read-only; Campaign 2
requirements are specified below):

- `scope`: `execute_demo_campaign`; `campaign_id`: `demo-review-campaign-v1`.
- `approved`, `operator_confirmed`, `budget_not_invoice_cap_ack`: explicit true.
- Canonical `plan_path` and `ledger_directory`, fixed to the approved private campaign.
- `plan_sha256`, `guard_sha256`, `pricing_sha256`, and exact `sdk_versions` from the
  reviewed dry-run. The guard hash also covers the backend service dependencies.
- `maximum_usd`: string `0.30`; `max_requests`: integer 16.
- Timezone-aware `created_at`, `expires_at` (at most four hours), and
  `pricing_checked_at` (not in the future and at most 24 hours old).

This artifact is a local operator attestation, not an independently authenticated
signature or proof of provider account access. Approval must reflect an actual user
instruction; this documentation is not authorization. Do not fabricate timestamps,
pricing checks, observed returned-model IDs, account readiness or approval evidence.
The unchanged plan's original application commit is historical; current executable
content is independently pinned by the approval's guard/dependency hash.

Only after that approval, use the CLI's explicit `--execute --authorization` options.
Do not run an unguarded app request, browser click, provider probe or second runner.
Legacy backend-readiness checks remain available for historical/fixture compatibility.
For any future executable successor, the normal backend and Vite must be stopped as described below;
the guard verifies local disabled configuration and independent database/model readiness.
The CLI uses its existing safe environment loader and never prints secret values.

## Accounting and limitations

Every reserved hold remains consumed, including failures and uncertain delivery.
Original planned holds total $0.262 under the separate $0.30 demo ceiling; unused
headroom does not authorize another request. Zero retries/fallbacks/continuations,
one changed file, 3,000 diff characters, 3,000 generation tokens including thinking,
30-second provider timeout, and at least 15 seconds between starts are mandatory.

Native usage bounds and the unchanged approved pricing profile determine a
conservative usage estimate (including the approved extra input-cost allowance).
It is **not an invoice cap**, tax estimate, or independent verification of prices.
Missing/malformed usage, an unexpected model or an exceeded bound halts without
refund or retry. Auth/quota/model access and actual returned IDs can only be
observed on an explicitly authorized request, which may still be billed on failure.

New reviews are saved through the existing atomic persistence service. The guard's
private request-to-review-ID map separates demo PRs 16–23 from all frozen benchmark
records/scoring. No migration or existing-record update is performed. Live DB
persistence, external authentication and crash behavior of real providers have not
been tested by the offline suite. OS-user tampering and an independent client using
its own credentials are outside this guard's trust boundary.

## Explicit multi-campaign support

`campaigns.py` is a trusted, version-controlled registry, not automatic directory
execution. It pins the exact canonical paths and sealed plan hashes for three scopes:

| Campaign | Requests | Planned holds | Independent ceiling | Execution capability |
| --- | ---: | ---: | ---: | --- |
| `demo-review-campaign-v1` | 16 original | $0.262 original | $0.30 original | Permanently read-only |
| `demo-review-campaign-v2` | 13 original slots 04–16 | $0.177 original | $0.20 original | Permanently read-only |
| `demo-review-campaign-v3` | 11 original slots 06–16 | $0.169 proposed | $0.20 proposed | Requires fresh explicit authorization |

The first campaign remains halted with its original states, two saved reviews,
third unresolved observation, three consumed slots and $0.085 holds. Inspection
validates its historical authorization at the recorded start time and its original
executable pin. It does not reinterpret historical findings using current result
normalization, extend an authorization, or make the campaign writable. `begin`,
`reserve`, `append`, and execution reject this registered read-only campaign.

Campaign 2's immutable planning file still says `blocked_not_executable` and has no
spending authority. Accepting its registered planning schema is not approval. The
old text and null execution hash remain historical planning fields; the **fresh
separate authorization** must pin the reviewed executable's actual fingerprint.
The guard also requires exact Campaign 2 case/request lists inherited from the
sealed original plan. Any pricing, model, slot, path or plan-seal change requires
review and an explicit registry update; there is no automatic substitution.

All executable registered campaigns acquire a common owner-only nonblocking lock
at `.demo-private/.demo-guard-campaigns.lock`, then their own campaign lock. A
create-only claim and independent receipt/event ledger remain next to each plan.
The shared lock is held through cleanup and persistence verification. Dry-run and
inspection acquire no locks and create no execution state.

The exclusion identity includes normalized repository/PR, immutable **base and
head revisions**, payload SHA-256, provider and requested model. Slot IDs and
campaign IDs do not evade an exclusion. Every predecessor reservation is consumed,
including reservations with no dispatch, dispatch with no observation, rejected
responses, and completed reviews. A missing claim/receipt/approval, truncated or
changed chain, interrupted publication, altered historical executable pin, or
unexpected campaign directory fails closed. Historical inventory reads are bounded
to 256 entries, 128 files and 2 MB per file before hashing contents. Campaign 2 pins the complete original
evidence inventory and terminal event through its sealed `origin` fields.

Predecessor checks run before reservation, after cooldown/revision checks just
before dispatch intent, and again in the actual outgoing transport callback before
the network delegate. The original database duplicate query still blocks any saved
review for the same repository/PR/provider, which is intentionally broader than the
content-identity check. Exclusive operator use is still required against independent
clients outside this guard; no database uniqueness migration is introduced.

Safe planning example (no network, database, environment loading or reservations):

```
PYTHON_DOTENV_DISABLED=1 backend/.venv/bin/python -B -m demo_guard \
  --campaign demo-review-campaign-v2 --plan /absolute/private/demo-review-campaign-v2/plan.json --inspect
```

Dry-run prints `ordered_requests_sha256` and `previous_campaigns_sha256` in addition
to the ordinary plan/executable/pricing hashes. Historical Campaign 2 authorization records were owner-only files inside its
`authorizations/` directory. They bound those two hashes, `campaign_id`, canonical plan and ledger paths, exact SDKs,
pricing, `max_requests=13`, `maximum_usd="0.20"`, fresh timezone-aware approval and
pricing timestamps, and the actual guard fingerprint. They retained explicit approval, four-hour
maximum expiry and 24-hour pricing-freshness checks.
Implementation and dry-run create no new authorization. Campaign 2 is archived;
these historical fields do not permit new approval or execution.

Only a separately authorized execution may use `--execute --campaign <exact-id>
--authorization <private-file>`. The explicit campaign must match the registered
plan. There is no campaign sweep, resume, retry, refund, hold transfer or general
bypass switch. Campaign 1 authorization cannot authorize Campaign 2. New campaigns
beyond these three need a separately reviewed registry and predecessor policy.

Tests inject synthetic registries, plans, approvals and ledgers solely in temporary
directories and use fake persistence/mock transports. Unregistered legacy fixtures
remain usable for offline tests, but both CLI execution and the real runtime reject
unregistered paths. The local OS user still controls code/evidence; hash chains are
not independent cryptographic signatures against that user. Keep private evidence
backed up. Future execution still requires separate safety review, fresh preflight,
operator attestations and explicit spending approval.


## Mandatory exclusive-operator procedure for executable successors

This is a prerequisite for a separately approved execution, not permission to stop
services or execute a campaign during development/review.

1. Finish existing requests, then stop **all** normal FastAPI/Uvicorn workers and
   reload supervisors and stop Vite for this project. Do not terminate unrelated
   processes. Close browser tabs/scripts that could initiate writes; pause any other
   review, static-analysis, benchmark or direct database-writing clients. An API with
   disabled AI flags still accepts static-analysis writes, so disabled flags alone
   are insufficient isolation.
2. Confirm ports 8000 and 5173 have no IPv4 or IPv6 loopback listener. Confirm no
   application copy on another port, cron job, notebook, evaluation runner or other
   database/provider writer is active. Keep the PostgreSQL service running. Do not
   alter credentials, schema, records or provider-enabled defaults.
3. Obtain fresh explicit operator approval for this scope. The separate private
   authorization must additionally contain `exclusive_operator_confirmed: true`,
   `application_isolation: "normal_services_stopped"`, and a truthful timezone-aware
   `exclusive_operator_checked_at` no more than four hours old and not in the future.
   These are operator attestations, not independently verified account access.
4. Run one guard process only. Local process flags must stay false. The guard checks
   both known listener ports before its claim/each readiness check and again in the
   outgoing callback before delegating a provider request. A listener, timeout or
   unknown probe error blocks execution without automatic retry/refund. Global and
   per-campaign locks still apply. Do not restart normal services while it runs.
5. After the process has exited, inspect the private ledger and saved IDs read-only.
   Keep uncertain attempts consumed. Restart the normal app only with all three AI
   flags explicitly false, and then verify `/health` and `/api/analysis-readiness`.
   No restart or service stop is performed automatically by this guard.

Port probes establish absence only at the probe instant; they do not reserve ports,
find arbitrary clients on other ports, or lock out direct PostgreSQL sessions.
The shared flock coordinates participating guards **only**. If exclusive operator
control cannot be established, do not execute; use a separately reviewed isolated
host/account/environment instead. This guard adds no migration or database
uniqueness constraint and cannot guarantee safety against a malicious same-OS user
rewriting code/evidence or launching independent credentialed clients.

SDK/HTTP logging is suppressed for the entire serial execution scope, including
imports, preparation and cleanup, with the prior logging threshold restored on all
exit paths. This protects against SDK DEBUG request-option dumps. Private bounded
journal/CLI diagnostics remain enabled; exception messages, prompts, response bodies
and keys are never added to them. The GitHub CLI receives only allowlisted OS and
GitHub auth/config variables and an explicit `github.com` host; AI keys, database
URLs and CLI debug settings are excluded. Normalized output is scanned both as
serialized JSON and as raw field strings, so escaped quotes cannot conceal a
credential-like literal from the existing sensitive-content rules.

## Finding-location halt diagnosis

Provider findings use one-based **patch positions**, counting the hunk header,
not source-file line numbers. Both added and removed changed-line positions are
valid; an explicit null position is valid when the provider cannot locate a
finding reliably. A removed-line finding has no corresponding head source line,
so persistence keeps that source location null rather than moving it to an added
line. Header, context and out-of-range positions are removed by the provider
normalizer with an explicit warning and partial status. The strict campaign guard
rejects that warning as `FINDING_LOCATION`; this is not permission to drop the
warning, guess a location or save a rejected campaign response.

The halted Campaign 2 Claude request retained a provider observation and this
failure code, but no raw/normalized finding payload. Its exact rejected numeric
position therefore cannot be reconstructed from the saved evidence. The code
alone does not establish a malformed schema, a removed-line rejection or an
adapter defect. Do not infer a valid result or retry to investigate it. The
cross-provider synthetic tests in `tests/test_finding_locations.py` exercise these
contracts through all three SDK adapters without provider requests. Existing
halted campaign evidence and historical reviews must remain unchanged.

### Ordinary application handling versus campaign acceptance

The normal review API already retains schema-valid finding content after an
unreliable patch position is replaced by explicit null. It returns the original
location warning and Partial status, and normal persistence stores that status,
provider/model identity and the finding without inventing a source line. Explicit
null and valid removed-line positions are also permitted; neither alone proves
incomplete input. Saved rows contain the Partial flag but not the original warning
list or patch-side provenance, so the UI must not invent a reason for a missing
source line or claim that files were omitted solely from that flag.

The historical Campaign 1/2 contracts are stricter: all Partial/warning results
remain rejected under their original policy. Presentation improvements and application persistence tests do
not change `result_valid`, executable hashes, budgets or halted campaign state.
No location-warning exception, automatic remapping, retry or recovery permission
is introduced. Campaign 3 uses the separately reviewed versioned policy below and still requires
fresh authorization; historical attempts must never be reinterpreted as accepted.


## Campaign 3: source-bound location-only Partial results

Campaign 3 is a separate sealed plan, never a resume of Campaign 1 or 2. It contains
only original slots 06–16: 3 OpenAI, 3 Claude and 5 Gemini calls, with $0.169 in
proposed holds under a separate proposed $0.20 ceiling. No prior funds transfer.
Both older campaigns are registry-level read-only with their actual original guard
hashes pinned. Historical inspection validates original authorizations at their
historical start time, chain/receipts and source identities without applying the
new result policy or rewriting any event. Their unresolved requests remain consumed.

The plan fixes `result_policy=location-null-v1`. It seals, for each PR, the exact
analyzed filename, GitHub patch SHA-256 and all valid changed patch positions.
`Runtime.prepare` independently derives this proof from the verified immutable
sources/patch and outgoing input. `evidence` requires exact proof equality before
any reservation. Results must then match that same file and position set; changing
both a finding and its returned coverage path cannot evade source binding.

The new policy accepts a Partial result **only** when:

- Input was complete and independently verified. Returned coverage has exactly
  that one analyzed file, no skipped/unretrieved files and the exact diff size.
- Every field passes strict schema validation without coercion or ignored extras.
  Existing sensitive-output, exact model, native usage, arithmetic and cost checks
  still pass. Schema-valid content remains an AI recommendation requiring human
  verification, not an independently proven defect.
- Every non-null finding position is a valid changed patch position. Explicit null
  never causes remapping or source-line guessing. Valid removed-line references
  are retained; their persisted head source line is null.
- `partial` is true and every warning is exactly the existing normalizer warning
  `An unreliable diff line reference was removed.` There must be at least one null
  finding per such warning. Repeated identical warnings are allowed only within
  that bound. Unknown/mixed warnings, unexplained Partial status, missing input,
  empty findings with a location warning, or invalid non-null locations halt.

Normal PostgreSQL persistence preserves all finding content, provider/requested/
returned model identities and the Partial flag. Verification compares that flag to
the validated result instead of falsely requiring a non-Partial row. Original
warning details remain in the private validated result event; the existing database
stores the Partial flag but not the warning list. No migration is introduced.

Safe read-only preparation (no authorization, locks, reservations or execution):

```
PYTHON_DOTENV_DISABLED=1 backend/.venv/bin/python -B -m demo_guard \
  --campaign demo-review-campaign-v3 --plan /absolute/private/demo-review-campaign-v3/plan.json --inspect
```

The dry-run reports the policy and actual hashes. A future Campaign 3 authorization must bind
this new exact plan/executable, slots, SDK/pricing profiles and both predecessor
inventories, with fresh expiry and exclusive-operator attestations. Campaign 1/2
approvals cannot authorize it. All existing locks, serial execution, one-shot claims,
per-request durable holds, 11-request maximum, zero retries/fallbacks/continuations,
3,000 generation-token cap, 30-second timeout and cooldown remain enforced.

The normal application can stay running during this read-only preparation. Paid
execution still requires the documented exclusive-operator isolation: no normal
API/Vite listeners or other writers. Do not stop services during preparation or
bypass that future gate. No Campaign 3 authorization or execution is created by
this implementation or its tests; tests use only synthetic temporary artifacts.
