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
| Roles | `admin` and `user`. Administrators assign developer permissions and quotas for PR fetching, static scans and AI reviews; global provider flags still apply. GitHub comment preparation/publication remains administrator-only |
| Privacy | Repositories have no unscoped reads. Other owners' records return 404. Administrators manage accounts but cannot read other accounts' reviews or scans |
| Recovery | Single-use, 30-minute reset links: self-service by email (`/forgot-password`), issued by an administrator (emailed; shown to the administrator only if delivery fails), or `python -m auth_cli issue-reset`; links use the URL fragment; all sessions are revoked on reset |
| Email verification | New registrations must confirm their address (24-hour, single-use link) before an administrator can approve them or they can sign in. Accounts created before `0008` are grandfathered |
| Reauthentication | Changing email, connecting or disconnecting GitHub, and changing the password require the current password, throttled like sign-in |
| Sessions | Account settings list each session with a coarse device label (for example "Chrome on macOS", never the raw user agent or IP) and can sign out one session, all others, or every session |
| Accounts | Deactivated, never deleted (ownership foreign keys use `RESTRICT`) |
| Audit | `auth_events` records sign-ins, failures, approvals, role and password changes without IP addresses, tokens or passwords |

Configuration: `SESSION_COOKIE_SECURE` (default `true`; set `false` only for plain-HTTP local
development) and `APP_ALLOWED_ORIGINS` (default `http://localhost:5173,http://127.0.0.1:5173`).
The Vite dev server proxies `/api` and `/health` to FastAPI so cookies stay first-party.

## Email verification and notifications

| Event | Email |
| --- | --- |
| Registration | Verification link (`/verify-email#token=…`); an existing address instead receives an "account already exists" notice at most hourly, so the response never reveals which addresses are registered |
| Approval / rejection | Notice to the applicant; the administrator sees whether it was sent, failed or skipped. The status change applies either way |
| Password reset | Link to `/reset-password#token=…`; once emailed, the administrator response omits the token |
| Password changed or reset | Notice to the account address |
| Email change | Confirmation link to the new address (the current address stays active until confirmed); on confirmation, a masked notice to the old address and every session is signed out |

Verification pages require an explicit **Confirm email address** click, so mail scanners that
prefetch links cannot use them. Repeat clicks report "already verified"; expired or invalid links
are throttled per client (10 failures / 15 min). Resend and forgot-password requests always return
the same message, send at most one link per account per minute, and are limited to 20 per client
per hour. Registration and recovery emails are sent after the response, so timing does not reveal
whether an account exists. Delivery failures never fail the action; `auth_events` records only
`email_<sent|failed|skipped>_<kind>`, never addresses, links or bodies.

Delivery is configured with `EMAIL_DELIVERY` (see `backend/.env.example`):

- `outbox` (default) writes each message as an owner-only (`0600`) `.eml` file in
  `backend/.mail-outbox/` (ignored by Git). Nothing leaves the machine; open the file to follow a
  link during local development, and delete old files when done — they contain live links.
- `smtp` sends through `SMTP_HOST` with STARTTLS (587) or implicit TLS (465), certificate
  verification and a timeout. Plain SMTP is accepted only for a loopback relay.
- `disabled` sends nothing. Registrations then cannot be verified, so use it only for tests.

`PUBLIC_APP_URL` sets the origin used in links (https is required outside localhost).

## GitHub account connections

Each user can connect their own GitHub account in **Account → GitHub** and review pull requests
from repositories that account can read, including private ones. Without a connection, fetching
stays public-only exactly as before. Static analysis remains public-only.
Connected-account retrieval lives in `backend/user_github_service.py`, which extends the
public-only `github_service.py` (a frozen evaluation input that must not be edited).

| Property | Implementation |
| --- | --- |
| Flow | OAuth web flow with PKCE (S256) and `allow_signup=false`. Starting requires the current password |
| State | Random, stored only as a SHA-256 hash, bound to the signed-in user **and** session, single-use, 10-minute expiry. Starting again invalidates older links. A callback from another browser or session never connects anything |
| Callback | `GET /api/github/oauth/callback` always redirects to `/account?github=<fixed outcome>`; codes, states and GitHub error text are never reflected. `Referrer-Policy: no-referrer`, `Cache-Control: no-store` |
| Token storage | Encrypted with Fernet (`GITHUB_TOKEN_ENCRYPTION_KEY`; comma-separate keys to rotate, the first encrypts). Never returned, logged or sent to the browser. Expiring GitHub App tokens are refreshed on demand with a durable single-use claim; uncertain renewal requires reconnecting |
| Permissions | No OAuth scopes by default. Recommended: a **GitHub App** with read-only *Contents* and *Pull requests* permissions, so access is limited to repositories where it is installed. An OAuth App may set `GITHUB_OAUTH_SCOPES=repo` for private repositories (GitHub offers no read-only private scope for OAuth Apps) |
| Isolation | One GitHub account links to one user. A user's token is used only for that user's own requests |
| Disconnect | Password-confirmed; deletes the stored token and asks GitHub to revoke the grant (best effort; the UI says if manual revocation is needed) |

Setup: register the app with callback `PUBLIC_APP_URL` + `/api/github/oauth/callback`, then set
`GITHUB_OAUTH_CLIENT_ID`, `GITHUB_OAUTH_CLIENT_SECRET` and `GITHUB_TOKEN_ENCRYPTION_KEY` in
`backend/.env` and restart FastAPI. Until all three are valid, the Account page says connections are
not configured. Follow the [local activation walkthrough](account-activation.md) for exact
App permissions, installation, local email testing and deployment log redaction.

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

- `0008_account_integrations` — additive: creates `email_verifications`, `github_connections`,
  `github_oauth_states` and `session_devices`. It changes no existing row and backfills nothing,
  so every existing account is treated as verified. Downgrading drops only these four tables
  (stored GitHub connections and pending verifications are discarded). Before `0008` is applied,
  the application keeps its previous behaviour and the new account features report that the
  migration is pending.

## Verified behaviour

`backend/tests/test_auth_migrations.py` runs the full cutover on SQLite and, when
`AUTH_MIGRATION_TEST_PG_URL` names a disposable PostgreSQL database, on PostgreSQL 18 by
replaying the real 0001–0006 chain: 15 reviews and 5 scans with child rows keep identical
content checksums, only ownership changes, mismatched expectations change nothing, 0006 refuses
unassigned rows, and downgrades keep every record. The test refuses the application database.

`backend/tests/test_account_features.py` covers verification, notifications, email changes,
session management and GitHub connections against SQLite, an in-memory mailer and a mocked
GitHub. With `AUTH_MIGRATION_TEST_PG_URL` it also runs `0007 → 0008 → 0007 → 0008` on PostgreSQL
with populated tables and checks every existing table's content checksum is unchanged.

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
