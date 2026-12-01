# Capstone demonstration guide

A 15–20 minute walkthrough of the AI-Powered Pull Request Review & Software Quality Assistant
for the **December 2, 2026** presentation. Sections 3–4 use saved data only. Section 5 shows
optional live requests (one or two small AI reviews of a few cents each, and a local Semgrep
scan). Each one starts only when you click it.

## 1. Before the presentation

### 1a. Pricing (no action needed on Dec 2)

Live AI reviews refuse to run unless the price catalog in `backend/pricing/models.json` has been
verified against the official pricing pages and is still within its validity window (a
deliberate spending safeguard; the normal maximum is 24 hours). For the presentation there is a
temporary, time-boxed exception (`PRESENTATION_EXPIRY` in `backend/review_pricing.py`). The
catalog was verified **2026-12-01 01:01 UTC** and stays valid until
**2026-12-02 11:59 PM CST (2026-12-03 05:59 UTC)**. At that instant it expires normally, and the
24-hour limit applies again to every future catalog.

Check it any time: `PYTHONPATH=backend backend/.venv/bin/python -B -m review_pricing`.
If it has expired, everything else still works. Only **Estimate/Analyze** reports "Fresh
verified pricing is unavailable", and no request or reservation is made. Re-verify the official
pages (`backend/pricing/README.md` → *Sources*) before updating the dates.

### 1b. Start and check (5 minutes)

```bash
cd /Users/krenki/Desktop/Capstone
scripts/dev.sh start      # PostgreSQL 18, FastAPI, Vite; prints a health line for each
scripts/dev.sh status     # all lines OK
scripts/dev.sh backup     # optional safety copy of the database (owner-only, backups/)
```

- Open **http://127.0.0.1:5173**. Always use `127.0.0.1`, never `localhost`, because cookies
  are per host.
- Sign in once with each account to confirm the passwords. Use a second browser profile (or a
  private window) for the developer so you can switch without signing out.
- On Krenki's **Account** page, click **Show accessible repositories** to refresh the GitHub token.
- Keep a terminal open with `scripts/dev.sh status`.

| Command | Purpose |
|---|---|
| `scripts/dev.sh start [--reload]` | Start anything not running; health and readiness checks |
| `scripts/dev.sh status` | One line per component; exit 1 if anything is down |
| `scripts/dev.sh stop [--db]` | Stop FastAPI and Vite (and PostgreSQL with `--db`) |
| `scripts/dev.sh restart` | Stop, then start (needed after editing `backend/.env`) |
| `scripts/dev.sh logs backend\|frontend` | Follow logs in `.run/` |
| `scripts/dev.sh backup` | `pg_dump` to `backups/`, verified with `pg_restore --list` |

## 2. Accounts, configuration and data

| Account | Role | Configuration |
|---|---|---|
| Your **administrator** account | `admin` | Exempt from developer quotas (not from pricing, provider flags or size limits). Owns 15 saved AI reviews (OpenAI, Anthropic Claude, Google Gemini) and 6 saved Semgrep scans |
| **Krenki** (developer) | `user` | GitHub connected as **@krenares**. Permissions: PR fetching, AI reviews with **OpenAI, Claude and Gemini**, static analysis. Quota: **4 reviews and $2.00 per UTC month**, 100,000 input / 4,000 output tokens per review |

Use the real passwords you set; they are not stored in this repository.

Global configuration (`backend/.env`): all three AI providers are enabled with their API keys.
GitHub comment **publication is disabled** (preview/copy only). Email uses the local outbox
(`backend/.mail-outbox/`). Saved reviews are visible only to their owner, so the administrator's
data and Krenki's data are shown from separate sign-ins.

| Saved data (administrator) | Use it for |
|---|---|
| `krenares/ai-pr-review-test-cases` **PR #1**: Anthropic + Gemini reviews, **6 Semgrep scans** | AI Comparison and Combined Assessment |
| PRs #16, #19, #20, #21: two providers each | Further comparisons |
| `psf/requests` #7636: two OpenAI reviews | Real-world public PR |
| Krenki: **OpenAI, Claude and Gemini** reviews of `ai-pr-review-test-cases` **PR #1** plus **1 Semgrep scan**, and an OpenAI review of `psf/requests` #7636 (4 reviews) | **Three-provider AI Comparison** and Combined Assessment; developer history and isolation |
| Private PR `https://github.com/krenares/ai-pr-review-assistant/pull/1` (open, never merge) | Private GitHub access through OAuth |

The full three-provider comparison is in **Krenki's** account (PR #1). The admin's PR #1 has Anthropic and Gemini only.

## 3. Walkthrough: administrator (saved data, no cost)

| # | Action | Expected result |
|---|---|---|
| 1 | Show `scripts/dev.sh status`, open the app, toggle the theme (top right) | All green; sign-in page in light and dark |
| 2 | Sign in as admin → lands on **Admin Dashboard**, then open **My Dashboard** | Admin Dashboard: total, active, pending and deactivated accounts. My Dashboard: the admin's saved-review totals, findings, severity mix and providers |
| 3 | **Review History** → open a review | Summary, findings with severity/category/file/line, reviewed and skipped files, requested vs. returned model, token usage |
| 4 | **AI Comparison** → `krenares/ai-pr-review-test-cases`, PR `1` | Anthropic and Gemini side by side; the OpenAI slot is honestly shown as having no saved review |
| 5 | **Static Analysis → History** → open a scan | Semgrep CE findings, coverage (files scanned/skipped), rule-set version and disclaimer |
| 6 | **Combined Assessment** → same PR → **Load Saved Assessment** | Saved AI reviews plus the latest completed Semgrep scan, with revision-alignment limitations (read-only) |
| 7 | Open a review → **GitHub comments** | Prepared comment preview and copy; publication is disabled by configuration |
| 8 | **Admin → Users** | Accounts with status, role and email verification; approve/suspend/role/password-reset actions. Approval requires a verified email |
| 9 | **Admin → Users** → Krenki → permissions | Fetch, static and AI switches; providers; monthly reviews/budget; token limits; current month's usage and remaining allowance. Every change is recorded as an audit event (`developer_policy_updated`) |
| 10 | **New Review** → paste the private PR URL → **Fetch** | Refused with "Public pull request not found…": the admin has no GitHub connection and never borrows another user's |

## 4. Walkthrough: developer Krenki (saved data and GitHub, no cost)

| # | Action | Expected result |
|---|---|---|
| 11 | Sign in as Krenki → **Dashboard** | Allowance card: 4 reviews and $2.00 per month, with 2 reviews and about $1.98 remaining for December; OpenAI, Claude and Gemini enabled. Saved-review totals: 4 |
| 11a | **AI Comparison** → `krenares/ai-pr-review-test-cases`, PR `1` | **OpenAI, Claude and Gemini side by side** (all three available) |
| 11b | **Combined Assessment** → same PR → **Load Saved Assessment** | All three AI reviews plus Krenki's Semgrep scan |
| 12 | **Review History** | Only Krenki's own reviews. The admin's 15 are invisible (per-user isolation) |
| 13 | **New Review** → private PR #1 → **Fetch Pull Request** | Title "docs: describe the private pull request fetch check…", author `krenares`, `test/private-pr-fetch → main`, 1 file, +7/−0, expandable diff. **Do not analyze the private PR** |
| 14 | **Account** | Profile, verified email, GitHub **@krenares** connected (token encrypted server-side), accessible repositories, active sessions with device labels and revoke buttons |
| 15 | Narrow the window to 390 px (DevTools device mode) | Navigation collapses to a menu; no horizontal scrolling |

## 5. Live features (optional, paid / creates data)

Krenki's saved data already covers the three-provider comparison and the combined assessment
(steps 11a–11b). Do a live run only if you want to show one. Krenki has **2 reviews left in
December**, so run at most two. Use `https://github.com/krenares/ai-pr-review-test-cases/pull/1`
(a deliberately flawed test PR).

| # | Action | Expected result |
|---|---|---|
| 16 | **New Review** → Fetch → choose a provider (e.g. **Claude** `claude-haiku-5-5`) → read the estimate | Maximum reservation about **$0.003** (OpenAI about $0.004, Gemini about $0.019) with no blocking reasons; **Analyze** enabled |
| 17 | **Analyze** | Findings in about 10–30 s; saved to history; allowance drops by one review and the reserved hold. AI Comparison then shows the newest review for that provider |
| 18 | **Static Analysis** → same PR → **Run Static Analysis** | Local Semgrep CE scan (no AI cost), saved to Scan History |

Quota behavior to point out: the estimate states the maximum hold before anything runs.
Reservations are taken atomically before the provider call and never refunded. When reviews or
budget run out, the estimate shows `review_limit`/`spend_limit` and **Analyze** stays disabled.
Only one analysis runs at a time, followed by a short cooldown.

### Optional: registration, email verification and password reset

This creates a real account, so only do it if you want one:

1. Register at **Request access**.
2. Open the newest file in `backend/.mail-outbox/` and click **Confirm email address**. These are
   local `.eml` files; "delivered" means "file written", not "email sent".
3. Approve the account as admin, then sign in.

**Forgot password** writes a reset link to the outbox the same way. Without creating data, the
same flows are proven by `OutboxFlowTests` (section 6).

### Optional: GitHub OAuth live

On Krenki's **Account** page: **Disconnect**, then **Connect GitHub** (confirm the password), then
authorize on github.com. You are returned as **@krenares**. This needs internet and your GitHub login.

## 6. Test evidence (offline, no paid requests)

```bash
cd /Users/krenki/Desktop/Capstone
export PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false ANTHROPIC_ANALYSIS_ENABLED=false GEMINI_ANALYSIS_ENABLED=false
(cd backend && .venv/bin/python -B -m unittest discover -s tests)
PYTHONPATH=backend:backend/tests:. backend/.venv/bin/python -B -m unittest discover -s demo_guard/tests -q
backend/.venv/bin/python -B -m unittest discover -s evaluation/scoring -p 'test_*.py'
(cd frontend && npm test && npm run build)
```

Focused proofs:
- `test_account_validation.OutboxFlowTests`: registration → verification → approval → login →
  password/email change → logout.
- `PrivatePullRequestRouteIsolationTests`: private PR isolation over HTTP.
- `test_quotas` and `test_review_pricing`: quotas and pricing.
- `test_auth`: review history isolation.

## 7. Fallbacks

| Problem | What you see | Fallback |
|---|---|---|
| Pricing expired (only possible after Dec 2, 11:59 PM CST) | Estimate: "Fresh verified pricing is unavailable" | Show saved reviews and the comparison from section 3; see 1a |
| A component is down | `scripts/dev.sh status` shows `FAIL` | `scripts/dev.sh restart`; read the printed log tail |
| PostgreSQL stopped | Readiness: "FastAPI cannot reach PostgreSQL" | `scripts/dev.sh start` starts the Homebrew service |
| Port 8000/5173 in use | "Port … is in use by another program (PID …)" | Stop that process (`kill <PID>`), then start again |
| Provider error (key, billing, model access, outage) | The review fails with a provider message; the hold stays reserved | Try another provider, or show the saved results of that provider |
| Cooldown/busy | "Another analysis is running" or a retry delay | Wait the stated seconds |
| No internet / GitHub down or rate-limited | Fetch shows a GitHub error | Everything except fetching, connecting and analyzing still works from PostgreSQL |
| GitHub connection expired | "Reconnect GitHub in Account settings" | Account → Disconnect → Connect GitHub |
| Login loops back to sign-in | Session cookie not kept | Use `127.0.0.1`. In Safari, set `SESSION_COOKIE_SECURE=false` in `backend/.env` and run `scripts/dev.sh restart` |
| Developer allowance exhausted | `review_limit` / `spend_limit` | Admin → Users → raise the monthly limits, or demonstrate as admin |

## 8. Implemented vs. requires configuration

| Capability | Status |
|---|---|
| Accounts, email verification, admin approval, sessions, CSRF/origin checks, password reset, account settings | **Working locally** (email via local outbox files) |
| User management, developer permissions, monthly quotas, usage reservations, cost estimate, audit events | **Working** (audit events are stored in `auth_events`; there is no audit viewer page) |
| Review history, saved-review detail, AI comparison, combined assessment, dashboard | **Working** (saved data) |
| Public and private PR fetching (GitHub App OAuth, @krenares) | **Working** (needs internet) |
| Live AI reviews (OpenAI `gpt-6-luna`, Claude `claude-haiku-5-5`, Gemini `gemini-3.6-flash`) | **Enabled locally.** Pricing valid through Dec 2, 11:59 PM CST; each run costs money |
| Static analysis (Semgrep CE 1.185.0, 10 project rules) | **Enabled** for admin and Krenki (local toolchain `backend/.tools/semgrep`) |
| GitHub comment preparation (preview/copy) | **Working** |
| GitHub comment publication | **Implemented, disabled.** Needs a write token, confirmation flag and repository allowlist |
| Real email delivery (SMTP) | **Requires configuration** |
| Production deployment | **Not done.** See [deployment blockers](deployment.md#deployment-blockers) |
