# Capstone demonstration guide

A 12–15 minute walkthrough of the AI-Powered Pull Request Review & Software Quality Assistant,
using the existing local data. **No AI request, static scan or GitHub comment is made during the
demo**; every step is read-only except signing in.

## 1. Before the presentation (5 minutes)

```bash
cd /Users/krenki/Desktop/Capstone
scripts/dev.sh start      # PostgreSQL 18, FastAPI, Vite; prints a health line for each
scripts/dev.sh backup     # optional safety copy of the database (owner-only, backups/)
```

Expected output: five `OK` lines ending with `Open http://127.0.0.1:5173`. Then:

- Open **http://127.0.0.1:5173** (always `127.0.0.1`, never `localhost` — cookies are per host).
- Sign in once with each account below to confirm passwords. Close other tabs.
- Optionally check **Account → GitHub → Show accessible repositories** so the GitHub token is fresh.
- Keep `scripts/dev.sh status` handy in a terminal.

| Command | Purpose |
|---|---|
| `scripts/dev.sh start [--reload]` | Start anything not running; health and readiness checks |
| `scripts/dev.sh status` | One line per component; exit 1 if anything is down |
| `scripts/dev.sh stop [--db]` | Stop FastAPI and Vite (and PostgreSQL with `--db`) |
| `scripts/dev.sh restart` | Stop, then start |
| `scripts/dev.sh logs backend\|frontend` | Follow logs in `.run/` |
| `scripts/dev.sh backup` | `pg_dump` to `backups/`, verified with `pg_restore --list` |

## 2. Demo accounts and data

| Account | Role | What it shows |
|---|---|---|
| Your **administrator** account | `admin` | 15 saved AI reviews (OpenAI, Anthropic Claude, Google Gemini) of `krenares/ai-pr-review-test-cases` and `psf/requests`, 6 saved Semgrep scans, account administration, developer permissions/quotas, GitHub comment preview |
| **Krenki** (developer) | `user` | GitHub connected as **@krenares**, private PR fetching, monthly allowance card, own isolated history (1 review) |

Use the real passwords you set; they are not stored in this repository. Best PR for **AI Comparison** and
**Combined Assessment**: `krenares/ai-pr-review-test-cases` #1 (two providers, six saved scans).
Also multi-provider: #16, #19, #20, #21. Private test PR: `https://github.com/krenares/ai-pr-review-assistant/pull/1`.

## 3. Recommended walkthrough

| # | Signed in as | Action | Expected result |
|---|---|---|---|
| 1 | — | Show `scripts/dev.sh status`, then open the app | All green; sign-in page. Toggle the theme control (top right) light ↔ dark |
| 2 | Admin | **Dashboard** | Saved-review totals, findings, providers represented |
| 3 | Admin | **Review History** → open a review | Summary, findings with severity/category, reviewed/skipped files, requested vs returned model |
| 4 | Admin | **AI Comparison** → `krenares/ai-pr-review-test-cases`, PR `1` | Side-by-side Anthropic and Gemini results; the missing OpenAI slot is shown honestly as unavailable |
| 5 | Admin | **Static Analysis → History** → open a scan | Semgrep CE findings per revision, coverage and disclaimer |
| 6 | Admin | **Combined Assessment** → `krenares/ai-pr-review-test-cases`, PR `1` → **Load Saved Assessment** | Saved AI reviews plus the latest completed Semgrep scan for the same PR, with revision-alignment limitations (read-only) |
| 7 | Admin | From a review: **GitHub comments** | Prepared comment **preview/copy**; publication is disabled by configuration |
| 8 | Admin | **Admin → Users** | Pending/active accounts; approval requires a verified email; per-developer permissions and monthly budgets |
| 9 | Admin | **New Review** → paste the private PR URL → **Fetch** | Refused with "Public pull request not found…": the admin has no GitHub connection, never borrows another user's, and GitHub hides private repositories from anonymous requests |
| 10 | Developer | Sign out, sign in as Krenki → **Dashboard** | Monthly allowance card: reviews and budget remaining, enabled providers |
| 11 | Developer | **New Review** → private PR #1 → **Fetch Pull Request** | Title "docs: describe the private pull request fetch check…", author `krenares`, `test/private-pr-fetch → main`, 1 file, +7/−0, expandable diff. **Do not click Analyze** |
| 12 | Developer | **Account** | Profile, verified email, GitHub **@krenares** connected (token encrypted server-side), accessible repositories, active sessions with device labels |
| 13 | Developer | **Review History** | Only Krenki's own review — the admin's 15 are invisible (per-user isolation) |
| 14 | — | Narrow the browser (or DevTools device mode, 390 px) | Navigation collapses to a menu; no horizontal scrolling |
| 15 | — | Optional: show the test evidence (below) | All suites pass offline |

**Talking points:** provider-neutral review schema; spend safety (disabled flags, expiring verified
prices, per-user reservations, no retries); privacy (owner-scoped queries, hashed session and reset
tokens, Fernet-encrypted GitHub tokens, PKCE + session-bound OAuth state); evaluation methodology
with frozen ground truth (`evaluation/`).

### Optional: registration and approval flow

This creates a real account, so only do it if you want one: register at **Request access**, open the
newest file in `backend/.mail-outbox/` (local `.eml`; outbox delivery means "file written", not
"email sent"), click **Confirm email address**, approve it as admin, then sign in. Without creating
data, the same flow is proven by `OutboxFlowTests` (below).

## 4. Test evidence (offline, no paid requests)

```bash
cd /Users/krenki/Desktop/Capstone
export PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false ANTHROPIC_ANALYSIS_ENABLED=false GEMINI_ANALYSIS_ENABLED=false
(cd backend && .venv/bin/python -B -m unittest discover -s tests)
PYTHONPATH=backend:backend/tests:. backend/.venv/bin/python -B -m unittest discover -s demo_guard/tests -q
backend/.venv/bin/python -B -m unittest discover -s evaluation/scoring -p 'test_*.py'
(cd frontend && npm test && npm run build)
```

Focused proofs: registration → verification → approval → login → password/email change →
logout (`test_account_validation.OutboxFlowTests`); private PR isolation over HTTP
(`PrivatePullRequestRouteIsolationTests`); quotas (`test_quotas`); review history isolation (`test_auth`).

## 5. Fallbacks

| Problem | What you see | Fallback |
|---|---|---|
| A component is down | `scripts/dev.sh status` shows `FAIL` | `scripts/dev.sh restart`; read the printed log tail |
| PostgreSQL stopped | Readiness: "FastAPI cannot reach PostgreSQL" | `scripts/dev.sh start` starts the Homebrew service |
| Port 8000/5173 in use | "Port … is in use by another program (PID …)" | Stop that process (`kill <PID>`), then start again |
| No internet / GitHub down or rate-limited | Fetch shows a GitHub error | Everything except fetching and connecting still works from PostgreSQL. Show saved reviews, comparison and scans; for private access show the PR on github.com and the isolation tests |
| GitHub connection expired | "Reconnect GitHub in Account settings" | Account → Disconnect → Connect GitHub (needs internet + your GitHub login) |
| Login loops back to sign-in | Session cookie not kept | Use `127.0.0.1` (not `localhost`); in Safari, set `SESSION_COOKIE_SECURE=false` in `backend/.env` for local HTTP and restart |
| Asked to run a live AI review | Analyze reports providers disabled | Intentional: live AI calls cost money and need explicit approval. Show saved reviews from all three providers instead |
| Asked to run a static scan | — | Show saved scans; a live scan needs the local Semgrep toolchain and approval |

## 6. Implemented vs. requires configuration

| Capability | Status |
|---|---|
| Accounts, email verification, admin approval, sessions, CSRF/origin checks, password reset, account settings | **Implemented and working locally** (email via local outbox files) |
| Developer permissions, monthly quotas, usage reservations, review cost estimate | **Implemented** |
| Review history, saved-review detail, AI comparison, combined assessment, dashboards | **Implemented** (uses saved data) |
| Public PR fetching | **Implemented** (needs internet) |
| GitHub App connection and private PR fetching | **Implemented and configured locally** for @krenares / `krenares/ai-pr-review-assistant` |
| Static analysis (Semgrep CE, 10 project rules) and scan history | **Implemented**; live scans need the local toolchain in `backend/.tools/semgrep` |
| Live AI reviews (OpenAI, Claude, Gemini) | **Implemented, disabled by configuration** — requires API keys, enable flags, current verified prices and explicit approval |
| GitHub comment preparation (preview/copy) | **Implemented** |
| GitHub comment publication | **Implemented, disabled** — requires a write token, confirmation flag and repository allowlist |
| Real email delivery (SMTP) | **Requires configuration** |
| Production deployment | **Not done** — see [deployment blockers](deployment.md#deployment-blockers) |
