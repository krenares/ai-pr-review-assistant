# Authentication and ownership

PR Review Assistant uses PostgreSQL-backed server sessions. Every saved review and static
scan belongs to exactly one account, and every read is scoped to the signed-in owner.

## Design

| Area | Implementation |
| --- | --- |
| Passwords | Argon2id via `pwdlib[argon2]`; transparent rehash on sign-in; 12–128 characters |
| Sessions | Random 256-bit token in an `HttpOnly; SameSite=Lax; Secure` cookie (`prr_session`); only its SHA-256 hash is stored; 8 h idle / 7 days absolute |
| CSRF | Per-session token returned by `GET /api/auth/session`, required as `X-CSRF-Token` on every authenticated mutation, plus an origin allowlist for all `/api` mutations |
| Throttling | Persistent in `login_throttles`: 5 failures per account and 100 per client per 15 minutes, 20 registrations per client per hour, 10 failed reset attempts per client per 15 minutes |
| Registration | `POST /api/auth/register` creates a **pending** account; identical response for new and existing emails; never signs in |
| Roles | `admin` and `user`. AI reviews, static scans, GitHub fetching, model discovery, readiness and GitHub comments are administrator-only |
| Privacy | Repositories have no unscoped reads. Other owners' records return 404. Administrators manage accounts but cannot read other accounts' reviews or scans |
| Recovery | Single-use, 30-minute reset links issued by an administrator (UI) or `python -m auth_cli issue-reset`; links use the URL fragment; all sessions are revoked on reset |
| Accounts | Deactivated, never deleted (ownership foreign keys use `RESTRICT`) |
| Audit | `auth_events` records sign-ins, failures, approvals, role and password changes without IP addresses, tokens or passwords |

Configuration: `SESSION_COOKIE_SECURE` (default `true`; set `false` only for plain-HTTP local
development) and `APP_ALLOWED_ORIGINS` (default `http://localhost:5173,http://127.0.0.1:5173`).
The Vite dev server proxies `/api` and `/health` to FastAPI so cookies stay first-party.

## Migrations

- `0005_auth_and_ownership` — additive: creates `users`, `user_sessions`,
  `password_reset_tokens`, `login_throttles`, `auth_events`; adds nullable `user_id` to
  `reviews` and `static_analysis_runs`. No existing value changes.
- `0006_require_ownership` — refuses to run while any row is unassigned, then sets both
  `user_id` columns `NOT NULL`.

Between them, `python -m auth_cli bootstrap-admin` creates the first administrator and, in one
transaction, assigns every unowned row to it only if the unowned counts equal the operator's
expected counts. It writes nothing except `user_id`.

Until 0006 is applied, the API fails closed: `/health` works, protected routes return 401
without a session and 503 when account storage is needed.

## Verified behaviour

`backend/tests/test_auth_migrations.py` runs the full cutover on SQLite and, when
`AUTH_MIGRATION_TEST_PG_URL` names a disposable PostgreSQL database, on PostgreSQL 18 by
replaying the real 0001–0006 chain: 15 reviews and 5 scans with child rows keep identical
content checksums, only ownership changes, mismatched expectations change nothing, 0006 refuses
unassigned rows, and downgrades keep every record. The test refuses the application database.

## Cutover runbook (requires explicit approval)

Run from `backend/` with PostgreSQL 18 client tools (`/opt/homebrew/opt/postgresql@18/bin`).

1. **Stop FastAPI** (keep Vite running). No writes may happen during the cutover.
2. **Back up** with a custom-format dump readable only by you, outside the repository:
   `pg_dump -h 127.0.0.1 -p 5433 -U pr_review_app -d pr_review_assistant -Fc -f ~/pr-review-backups/pre-auth-YYYYMMDD.dump`
   then `chmod 600` the file.
3. **Prove the backup restores**: create a scratch database, `pg_restore` into it, and compare
   row counts for `reviews`, `findings`, `reviewed_files`, `static_analysis_runs`,
   `static_findings` and `static_analyzed_files` with the live database. Drop the scratch
   database afterwards.
4. **Record a baseline**: `python -m auth_cli status` → `revision: 0004_review_model_selection`
   plus the current `reviews` and `static_runs` counts (15 and 6 when this was written). Use these
   exact numbers below; the transfer refuses to run if they differ.
5. **Apply 0005**: `alembic upgrade 0005_auth_and_ownership`; `status` must show
   `unowned_reviews` and `unowned_static_runs` equal to the step 4 counts.
6. **Bootstrap the administrator** in an interactive terminal:
   `python -m auth_cli bootstrap-admin --expect-reviews <reviews> --expect-static-runs <static_runs>`
   (email, display name, hidden password twice, then type `TRANSFER`).
7. **Apply 0006**: `alembic upgrade 0006_require_ownership`; `status` must show zero unowned
   rows and `active_admins: 1`. Re-compare child row counts with step 3.
8. **Start FastAPI** with providers still disabled (add `SESSION_COOKIE_SECURE=false` for
   plain-HTTP local development) and sign in at `http://127.0.0.1:5173/login`. Confirm Review
   History and Scan History show the step 4 totals.

Rollback: before step 6 nothing has been reassigned; `alembic downgrade 0004_review_model_selection`
removes the auth schema while keeping all reviews and scans. After step 6, the same downgrade
also keeps every record, or restore the verified dump.
