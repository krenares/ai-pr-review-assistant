# Security review and deployment readiness

Reviewed November 30, 2026 at commit `a97123a` plus this change set. The application has been
verified **locally only**. It is not deployed, and the [blockers](#deployment-blockers) below
must be resolved before it is exposed beyond `127.0.0.1`.

## Credential exposure check

| Check | Result |
|---|---|
| Every blob in Git history (all refs, 736 objects) scanned for GitHub/OpenAI/Anthropic/Google keys, private keys, AWS keys and password-bearing PostgreSQL URLs, plus an exact match against every real `backend/.env` value | **No real credential found.** Pattern hits are synthetic test fixtures only (`backend/tests/test_database.py`, `backend/tests/test_readiness.py`) |
| `.env` files ever committed | None. `backend/.env` is ignored, mode `600` |
| Untracked local files (logs, backups, mail outbox, `.run/`, scratch output) scanned for real `.env` values | None found outside `backend/.env` |
| Frontend bundle / `VITE_` variables | Only `VITE_API_BASE_URL` (a URL). No secret reaches the browser |
| OAuth tokens | Stored only as Fernet ciphertext; plaintext found nowhere else in the database; callback `code`/`state` scrubbed from access logs |

**Rotation required now: none identified.** Rotate as a precaution if a value was ever pasted
into chat, a screenshot, a terminal recording or a shared machine — this review cannot see
those. For production, issue **new** credentials (database password, Fernet key, GitHub App
client secret, SMTP password, any AI keys) rather than copying development values.

## Controls verified

| Area | Implementation | Evidence |
|---|---|---|
| Passwords | Argon2 (pwdlib); dummy hash on unknown accounts to equalize timing; 12+ characters | `auth_service.py`, `test_auth.py` |
| Sessions | 256-bit random token, only SHA-256 stored; 8 h idle / 7 day absolute; `HttpOnly`, `SameSite=Lax`, `Secure` by default; revoked on password reset/email change | `auth_service.py`, `auth_routes.py` |
| CSRF | Per-session token required in `X-CSRF-Token` on every authenticated mutation (constant-time compare), plus an Origin/Referer allowlist on all `/api` mutations | Live check: cross-origin login → 403 |
| CORS | Explicit origin list (`APP_ALLOWED_ORIGINS`), credentials only for those origins, `GET`/`POST` only, fixed header list | Live check: foreign preflight gets no `Access-Control-Allow-Origin` |
| Authorization | Every data read scoped to the signed-in owner; administrators manage accounts but cannot read others' reviews; developer actions gated by per-user permissions/quotas checked before any upstream call | `test_auth.py`, `test_quotas.py`, route isolation tests |
| Throttling | Persistent (database) login/registration/reset throttles | `login_throttles` |
| Email flows | Single-use, hashed, expiring verification/reset tokens in URL fragments; generic responses (no account enumeration) | `test_account_features.py` |
| GitHub OAuth | GitHub App user authorization, PKCE S256, state hashed and bound to user + session, single-use via conditional UPDATE, 10-minute expiry; tokens Fernet-encrypted; refresh claimed durably; one GitHub account per user | `test_account_validation.py` |
| Private PR isolation | Only the connection owner's token is used for that owner's requests; other users/admins fall back to the public-only service | `PrivatePullRequestRouteIsolationTests` |
| AI spend | Providers disabled by default; explicit enable flag, verified price catalog that expires, per-user monthly budget reserved before dispatch, no automatic retries | `test_quotas.py`, `test_review_pricing.py` |
| Response headers | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, `Cross-Origin-Opener-Policy: same-origin` on every API response (route values such as the OAuth callback's `no-referrer` are preserved) | `backend/security_headers.py`, `test_readiness.py` |
| Error hygiene | Database/provider errors replaced with fixed messages; `/health/ready` reports only fixed words | `database.py`, `readiness.py` |

### Fixed in this change set

- **Allowance shown as "Permissions are unavailable".** `str(Decimal)` renders a zero with a scale
  as `0E-8`; the client (correctly) rejects scientific notation, so the dashboard and New Review
  allowance cards failed. Money fields are now always plain fixed-point text
  (`quota_service.plain_usd`). Regression test: `test_money_fields_are_plain_decimals_the_client_accepts`.
- Added `/health/ready` (database reachable + schema at the shipped Alembic head) for startup
  scripts and load balancers. `/health` remains a dependency-free liveness probe.
- Added `API_DOCS_ENABLED` (default `true` locally) to hide `/docs`, `/redoc`, `/openapi.json`.
- Added baseline security headers on API responses.
- Added a favicon (removes a 404 on every page load).

### Observations (accepted for the capstone, address before production)

1. **Login throttling keys on the client IP.** Behind a reverse proxy, run Uvicorn so it trusts
   `X-Forwarded-For` only from that proxy (`--proxy-headers --forwarded-allow-ips=127.0.0.1`
   when the proxy is on the same host). Otherwise every user shares one throttle bucket.
2. **Single worker only.** `AnalysisGuard` (one AI analysis at a time + cooldown) is in-process.
   Run exactly one Uvicorn worker, or move the guard into the database first.
3. **Non-browser mutations without `Origin`** are allowed past the origin check by design; they
   still need a valid session and CSRF token. Unauthenticated endpoints (login/registration)
   rely on throttling.
4. **HSTS and a Content-Security-Policy** must be added by the HTTPS reverse proxy (example below).
5. **Local backups** in `backups/` are owner-only but unencrypted and on the same disk.

## Deployment blockers

| # | Blocker | Why it blocks | Resolution |
|---|---|---|---|
| 1 | `backend/database.py` accepts only `127.0.0.1:5433`, database `pr_review_assistant`, role `pr_review_app` | A managed or remote PostgreSQL is rejected at startup. This guard deliberately protects the local evaluation data and is hash-pinned by `demo_guard` | Either run PostgreSQL 18 on the application host with the same identity, or make a reviewed change that allows a configured production target (and re-approve `demo_guard` pins) |
| 2 | No production email transport | `EMAIL_DELIVERY=outbox` writes local files; real users cannot verify email or reset passwords | Configure SMTP over TLS (`backend/.env.production.example`) and test deliverability |
| 3 | GitHub App is local | Callback is `http://127.0.0.1:5173/...`; installed "only on this account" | Register a production App (or update callback) with the HTTPS origin; new client secret and new Fernet key |
| 4 | No production web server configuration | Vite's dev proxy is development-only | Serve `frontend/dist` and proxy `/api`, `/health*` from one HTTPS origin (example below) |
| 5 | No process supervision / backups schedule | `scripts/dev.sh` is for local use | Use systemd/launchd (or a PaaS) with restart policy; schedule `scripts/db_backup.py` and copy dumps off-host; test restores |
| 6 | Static analysis toolchain is local | Semgrep lives in ignored `backend/.tools/semgrep` | Reinstall the pinned toolchain on the host (see `docs/static-analysis.md`) or leave static scans disabled for developers |

## Deployment checklist

**Before go-live**

- [ ] Blockers 1–6 resolved.
- [ ] New production credentials issued and stored only in the host's secret store or an owner-only `backend/.env` (`chmod 600`). Nothing in Git, CI logs or `VITE_` variables.
- [ ] `backend/.env.production.example` applied: `PUBLIC_APP_URL`/`APP_ALLOWED_ORIGINS` = the HTTPS origin, `SESSION_COOKIE_SECURE=true`, `API_DOCS_ENABLED=false`, all `*_ANALYSIS_ENABLED=false`, `GITHUB_COMMENT_PUBLICATION_ENABLED=false`.
- [ ] `frontend/.env.production` with empty `VITE_API_BASE_URL`; `npm ci && npm run build`.
- [ ] Database backed up (`scripts/db_backup.py`) and restore tested into a scratch database **before** any migration. Then `alembic upgrade head` with approval; `GET /health/ready` returns `ready`.
- [ ] Fernet key backed up with database recovery material.
- [ ] Bootstrap the first administrator with `python -m auth_cli bootstrap-admin` (see `docs/authentication.md`); do not reuse development accounts.
- [ ] Reverse proxy: TLS, HSTS, CSP, callback-query redaction in access logs, request-body size limit, `/docs` blocked.
- [ ] One Uvicorn worker with proxy headers trusted only from the proxy.

**After go-live**

- [ ] `/health` and `/health/ready` monitored.
- [ ] Register → verify email → admin approve → sign in → connect GitHub → fetch a PR works end to end.
- [ ] Cross-origin POST returns 403; `/docs` returns 404; cookies show `Secure; HttpOnly; SameSite=Lax`.
- [ ] AI providers remain disabled until a separately approved, budgeted rollout.

### Example process and proxy configuration (illustrative — adapt and review)

```bash
# Backend: one worker, loopback only, trust forwarded headers from the local proxy.
cd /srv/pr-review/backend
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1 \
  --proxy-headers --forwarded-allow-ips=127.0.0.1
```

```caddyfile
reviews.example.com {
	encode zstd gzip
	request_body { max_size 2MB }
	header {
		Strict-Transport-Security "max-age=31536000; includeSubDomains"
		Content-Security-Policy "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
		X-Content-Type-Options nosniff
		Referrer-Policy same-origin
	}
	@docs path /docs* /redoc* /openapi.json
	respond @docs 404
	handle /api/* { reverse_proxy 127.0.0.1:8000 }
	handle /health* { reverse_proxy 127.0.0.1:8000 }
	handle {
		root * /srv/pr-review/frontend/dist
		try_files {path} /index.html
		file_server
	}
	log {
		# Never log OAuth callback codes/states (verify syntax for your Caddy version).
		format filter {
			request>uri query {
				replace code REDACTED
				replace state REDACTED
			}
		}
	}
}
```

Docker is not required: the stack is one Python process, static files and PostgreSQL.
