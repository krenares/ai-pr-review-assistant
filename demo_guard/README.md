# Durable demo review guard

This is separate from the frozen evaluation harness. It reuses its **patterns**
(create-only fsynced artifacts, exclusive locks, consumed reservations, exact-input
transport checks), not its campaign IDs, ledger, budgets, source fixtures or outputs.
No package import or default CLI command generates a review or opens a database.

## Architecture and safety contract

- `core.py`: validates the private plan and its `plan.sha256` sidecar, all 16 ordered
  PR/provider slots, per-model prices and $0.262 holds under the $0.30 ceiling.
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
  flags to false, then verifies the original backend remains disabled. A killed
  runner therefore cannot leave an enabled worker behind. It may leave an uncertain
  billed request; that slot and hold remain consumed forever.

## Durable storage and crash handling

The production plan location is fixed to the approved sibling test-repository path.
Copied plans cannot select an alternate production ledger. Approval also binds its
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
Required fields:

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
The original backend must be available at 127.0.0.1:8000 with all providers disabled.
The CLI uses its existing safe environment loader and never prints secret values.

## Accounting and limitations

All 16 full holds remain consumed, including failures and uncertain delivery.
Maximum planned holds total $0.262 under the separate $0.30 demo ceiling; unused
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
