# AI-Powered Pull Request Review & Software Quality Assistant

A master's capstone project exploring how AI-assisted pull request reviews and static analysis can help developers improve code quality. The planned assistant will retrieve pull request information from GitHub, analyze proposed code changes, and present actionable review feedback through a web interface.

## Quick start (local, macOS)

```bash
scripts/dev.sh start     # PostgreSQL 18 (Homebrew service), FastAPI :8000, Vite :5173 + health checks
scripts/dev.sh status    # one line per component; exit 1 if anything is down
scripts/dev.sh stop      # stop FastAPI and Vite (add --db to also stop PostgreSQL)
```

Open <http://127.0.0.1:5173>. Processes run detached (they survive closing the terminal); PIDs and
logs are in the ignored `.run/` directory (`scripts/dev.sh logs backend`). The script never reads or
prints `backend/.env`; a missing virtual environment, `node_modules`, `.env`, PostgreSQL service or a
busy port produces a specific fix-it message. `GET /health` is liveness; `GET /health/ready` confirms
the database is reachable and the schema is at the shipped migration head.
`scripts/dev.sh backup` writes an owner-only `pg_dump` to `backups/`.

- [Demonstration guide](docs/demo-guide.md): accounts, walkthrough, expected results, fallbacks.
- [Security review and deployment readiness](docs/deployment.md): audit, blockers, checklist,
  production examples (`backend/.env.production.example`, `frontend/.env.production.example`).
- The manual per-terminal commands below still work.

## Authentication and private review history

Accounts use PostgreSQL-backed server sessions (Argon2id passwords, HttpOnly cookies, CSRF tokens, persistent sign-in throttling). New registrations verify their email address and then require administrator approval; account settings support email changes, per-device session sign-out and an optional per-user GitHub connection for private repositories (see [docs/authentication.md](docs/authentication.md)); AI reviews, static scans, GitHub fetching and comments are administrator-only; every saved review and scan is private to its owner. Migrations `0005`/`0006` and the one-time `python -m auth_cli bootstrap-admin` transfer are tested on isolated databases but **not yet applied** to the local database: until the approved cutover, the API fails closed and sign-in reports that the migration is pending. See [authentication design and cutover runbook](docs/authentication.md).

## Combined Software Quality Assessment (Step 13.4)

Open **Combined Quality Assessment** from AI Comparison, or visit `/quality-assessment`. Enter `owner/repo` and a positive PR number, then select **Load Saved Assessment**. A successful AI Comparison can prefill this form, but it still waits for an explicit action. The page makes only `GET /api/quality-assessment?repository=owner/repo&pr_number=1`; it never retrieves GitHub code, runs Semgrep, calls an AI provider or saves a report.

Selection reuses the existing AI repository query: the latest completed review for each of OpenAI, Anthropic and Gemini, with legacy Claude rows treated as Anthropic and model identifiers preserved. It independently selects the latest static run whose status is exactly `completed`. Both queries match repository owner/name case-insensitively and require the exact PR number. Timestamp descending, then UUID descending, breaks ties. Newer partial/unavailable static runs remain in Scan History rather than replacing the completed scan.

The response contains `repository`, `pr_number`, `status`, `ai` (the existing comparison contract), `static_analysis` (`selection`, `status`, and nullable `scan` using the existing saved-detail contract), `revision_alignment: "unknown"`, `historical_ai_revision: null`, limitations and a verification disclaimer. All three AI slots remain present in fixed order. A missing completed scan is explicit; an existing zero-findings scan is available. No matching completed records returns HTTP 200 with `status: "empty"`; invalid parameters return 422 and database failures return sanitized 503 rather than pretending sources are missing. Existing comparison/history contracts are unchanged.

The responsive report reuses AI comparison cards and the static-results component, keeps head and baseline findings separate, and links to every saved source. IDs, original/normalized severities, locations, rules/models, timestamps and available coverage are retained. A concise revision warning and expandable limitations explain that historical AI commit SHAs were not stored. Matching a PR does not establish matching input revisions or scopes. There is no global unique-defect count, agreement/accuracy inference, deduplication, or quality score. Finding counts, tokens, costs and coverage are not invented when unavailable.

Backend additions are `quality_schemas.py`, `quality_service.py`, an additive static repository read query, and the FastAPI route. Shared AI/static mapping functions are reused to avoid divergent logic. The aggregation uses a single existing database session and SELECTs only; it has no dependencies on GitHub/provider clients. The frontend adds `api/qualityAssessment.ts`, `pages/QualityAssessmentPage.tsx`, and `components/QualityAssessmentResults.tsx`, reusing existing validators and components. No dependency, model, migration, saved record, or provider configuration was changed.

Verification: **217 backend tests** and **69 frontend tests**, TypeScript checks and production build. Tests cover present/missing sources, empty versus zero-findings results, repository/PR isolation, deterministic completed-only selection, legacy provider identity, head/baseline provenance, unknown revisions, partial AI coverage, read-only queries, safe failures, input validation, explicit loading, saved links and no automatic requests. All provider/GitHub calls are forbidden or mocked; real scanner tests elsewhere in the backend suite use only synthetic local fixtures. Keep all live AI providers disabled.

### Gemini token accounting before evaluation costs

Gemini's stored `output_tokens` field may aggregate thinking and visible response tokens. The current `gemini_review_service.token_usage()` mapper sums `candidates_token_count` and the available `thoughts_token_count` before saving the shared output total. The database does not retain those two components separately, so historical stored output must not be labeled as visible response tokens alone or have thinking added again. Preserve historical records as saved; do not infer or backfill a missing breakdown. Before calculating evaluation costs, verify the distinction against available original usage metadata and the applicable model's billing semantics and pricing. Until that verification, monetary costs remain unavailable rather than being estimated from an assumed breakdown. This documentation changes no usage mapping or historical data.

## Static Analysis interface (Step 13.3)

Open **Static Analysis** in the sidebar at `/static-analysis`. Enter a public repository as `owner/repo` and a positive PR number, then select **Run Static Analysis**. The page makes one explicit POST to `/api/static-analyses`; opening the page, typing, or navigating does not start a scan. No AI provider is called. Live GitHub verification still requires explicit approval during development.

The results show the saved scan UUID, recorded start/completion timestamps, analyzer and rule-set versions/hash, head/target/baseline revisions, duration, status, warnings and file coverage. Findings are grouped by head and baseline; each shows its rule, source location and message. **Original scanner severity** (`INFO`, `WARNING`, `ERROR`) remains separate from **normalized severity** (`High`, `Medium`, `Low`). The combined finding-report count is not a count of unique defects. Unknown timing or baseline metadata is displayed as unavailable, and zero findings is not a safety guarantee.

Forms and results reuse the existing dashboard styles, timestamp component and keyboard-accessible expandable findings. Loading messages do not invent progress percentages. Skipped files, expected absent files, parser errors and omitted files have distinct coverage labels. A failed or timed-out browser request may still complete on the server, so the UI never automatically retries or scans another revision/provider. The request timeout allows for the existing bounded backend workflow. Refreshing the scan-entry page returns to the idle form without rescanning; use the saved-result link to reopen a result.

Implementation: `frontend/src/api/staticAnalysis.ts`, `frontend/src/pages/StaticAnalysisPage.tsx`, and `frontend/src/components/StaticAnalysisResults.tsx`; navigation/routing and scoped CSS extend the existing files. No dependency, backend API, database schema or saved record was changed. `npm test` passes **57 frontend tests** (29 earlier tests, 14 scan UI/API tests, and 14 history/detail regressions); TypeScript checks, the production build and all **206 backend tests** pass. Tests use mocked scan responses and local synthetic backend fixtures, with no live GitHub or AI requests.

### Static Analysis History and saved details

Select **Scan History** from `/static-analysis` to open `/static-analysis/history`. History uses `GET /api/static-analyses` with ten entries per page and the backend's `limit`/`offset` contract. It shows each saved scan's repository, PR number, status, creation timestamp, analyzer/rule versions and separate head/baseline finding counts. Empty, loading and unavailable-storage states never create sample records. Pagination is reflected in the URL and preserved by the detail-page back link.

After a successful scan, **Open saved scan** links to `/static-analysis/history/{scan_id}`. This route uses only `GET /api/static-analyses/{scan_id}`, supports direct opening and refresh, and reuses the Static Analysis Results component. The client explicitly maps stored `id` and combined findings with `revision_side`/`normalized_severity` into the shared display; it does not assume the GET shape matches the POST result. Original and nullable normalized severities remain distinct, and the saved creation timestamp is not substituted for unknown execution timing. Invalid IDs, missing records, malformed responses and server failures have separate safe feedback. The Static Analysis sidebar item remains active on nested routes.

History and detail refresh actions only read PostgreSQL-backed data: they never retrieve GitHub source, run Semgrep or call an AI provider. The GET client is in `frontend/src/api/staticHistory.ts`; pages are `StaticHistoryPage.tsx` and `StaticScanDetailPage.tsx`. Existing read-resource cancellation and stale-response handling are reused. History currently offers pagination and manual refresh, without filtering, deletion or editing.

## Static-analysis persistence (Step 13.2)

Dedicated static run, finding, and file-coverage storage is implemented separately from AI reviews. With additive migration `0003_static_analysis` applied, `POST /api/static-analyses` atomically saves completed-request results and returns `scan_id` plus a saved-detail `Location` header. Read-only `GET /api/static-analyses` and `GET /api/static-analyses/{scan_id}` provide paginated history and details without rescanning. Missing metadata stays null; head and baseline findings retain their original revision and severity.

**Migration `0003_static_analysis` was applied with explicit approval to local PostgreSQL 18 on port 5433 after backup recovery verification.** Schema, application-role permissions, and preservation of the existing three AI reviews were verified. Synthetic persistence checks were rolled back, leaving no static test records. FastAPI was restarted and health and static-history checks returned HTTP 200; all live AI providers remain disabled. On a fresh setup, static POST returns a safe 503 before scanning until the approved migration is applied. See [schema, API contracts, migration safety and verification](docs/static-persistence.md). **206 backend tests pass**. No frontend changes or AI requests were made for Step 13.2.

## Static-analysis backend foundation (Step 13.1)

An independent, manually triggered `POST /api/static-analyses` endpoint retrieves bounded complete changed files at immutable GitHub revisions and scans them with **Semgrep Community Edition 1.185.0** using ten project-owned local rules. It returns typed findings and per-revision coverage without AI calls or persistence. Python, JavaScript, TypeScript, Java, and classic C# rules were verified against synthetic local fixtures; full language-version support is not claimed.

See [static-analysis setup, API, limits, tested language coverage, and security notes](docs/static-analysis.md). The scanner is installed separately in ignored `backend/.tools/semgrep` using `backend/requirements-static.txt`, preserving the existing application dependency environment. Keep all AI providers disabled. No live GitHub scan was run during implementation; request approval before live verification. Frontend, database schemas, and saved reviews are unchanged.

## AI Model Comparison dashboard (Step 12.2)

Open **AI Comparison** at `/comparison`. Enter a GitHub repository in `owner/repo` format and a positive PR number, then select **Compare saved reviews**. Nothing is fetched on page load or while editing the fields. This action makes only a GET request to the comparison endpoint and never starts an AI review.

The dashboard shows OpenAI, Claude (Anthropic), and Google Gemini in that order. Each saved review includes its model, timestamp, summary, severity counts, expandable findings and fixes, token usage, file coverage, skipped-file reasons, and a link to its existing saved-review detail page. Missing providers and saved reviews with zero findings have different messages. Cards appear side by side on wide screens and stack on narrower screens; forms, links, and native expandable sections support keyboard navigation.

Loading, input validation, no completed reviews, and server/network failures have distinct states. Provider findings require developer verification; similar findings or severities do not establish agreement or accuracy. The current API does not store thinking-token breakdowns, costs, original PR file totals, coverage percentages, or commit revisions. Those metrics remain unavailable; displayed total tokens are explicitly the sum of stored input and output tokens. Reviews may cover different revisions or scopes.

Frontend files: `src/api/comparison.ts` contains the typed GET client, parameter validation, and response checks; `src/pages/ComparisonPage.tsx` handles the explicit form action and states; `src/components/ComparisonResults.tsx` renders provider cards using the existing timestamp component and review detail routes. Styles are scoped in `src/dashboard.css`. Existing finding/file validators are reused from `src/api/reviewHistory.ts`. No dependency was added.

Run `npm test` and `npm run build` from `frontend/` using the local Node.js toolchain documented below. Comparison tests use mocked fetch and actual rendered components, plus form-handler state tests, without reading environment files or calling providers. Keep all live-analysis gates disabled when inspecting saved comparisons.

## Saved-review comparison backend (Step 12.1)

The comparison API reads completed PostgreSQL reviews only. It never fetches GitHub, calls an AI provider, or creates/updates review records. All three live-analysis gates can remain disabled. Restart FastAPI to load the new route, preserving the disabled flags:

```bash
cd "/Users/krenki/Desktop/Capstone/backend"
source .venv/bin/activate
OPENAI_ANALYSIS_ENABLED=false ANTHROPIC_ANALYSIS_ENABLED=false GEMINI_ANALYSIS_ENABLED=false python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Request a comparison using an `owner/repository` identity and positive PR number:

```bash
curl --get 'http://127.0.0.1:8000/api/reviews/comparison' \
  --data-urlencode 'repository=krenares/ai-pr-review-test-cases' \
  --data-urlencode 'pr_number=1'
```

The route is registered before `/api/reviews/{review_id}` so `comparison` is not interpreted as a UUID. Existing history and analysis contracts remain unchanged. The comparison frontend is not implemented in this step.

Repository owner and name are stored separately with the casing returned by GitHub. Comparison matches each component case-insensitively and requires the exact PR number; the response repository is normalized to lowercase. It does not strip suffixes, guess repository aliases, or merge distinct owners/repositories. Query input must be an ASCII `owner/repository` identity (each part at most 100 characters); full URLs, extra path segments, whitespace, queries/fragments, and `.`/`..` repository names are rejected. PR numbers are positive integers bounded by the existing PostgreSQL integer column. Invalid/missing/unknown query parameters return 422. No completed matching reviews returns 404; storage failures return sanitized 503.

For each canonical provider, the query selects the latest **completed** review ordered by `created_at DESC, id DESC`. Ranking occurs after repository/PR/status filtering, so a newer review of another PR cannot replace the requested one. Legacy stored `Claude` rows share the `Anthropic` partition without modifying those records. Model identifiers remain separate and are never used to infer the provider. The fixed provider order is **OpenAI, Anthropic, Gemini**; every response has all three slots. Missing providers have `status: "missing"` and `review: null`, with explicit `available_providers` and `missing_providers` lists. One or two missing providers is a successful comparison when at least one completed review exists.

Available slots include review UUID/timestamp, stored provider name, actual model identifier, summary, severity counts, findings/recommendations/source lines, stored usage, and file coverage. Findings are ordered by severity, path, source line, and UUID; files are ordered by path and UUID. Parent selection is bounded to three reviews, with eagerly loaded child records in two additional SELECTs. There are no writes, migrations, or new dependencies.

### Honest unavailable values and comparison limits

- Input/output token counts are returned exactly as stored. `total_tokens` is their sum only when both are known, labeled `derived_from_stored_input_output`; otherwise it is null. This is not a recovered copy of the original provider total. Thinking counts were not stored separately and remain null with `thinking_tokens_status: "not_stored"`. Output totals may include reasoning, depending on the original provider.
- No trustworthy cost estimate or currency was persisted. `estimated_cost_usd` is always null with `cost_status: "not_stored"`; the API does not look up current prices or scrape estimates from documentation.
- Stored analyzed-file/diff-character counts and partial flags are preserved. Existing file rows provide known analyzed/skipped paths and reasons. If no file rows exist, detail status is `not_recorded` and analyzed/skipped lists are null. A stored false partial flag does not prove complete coverage when details are absent.
- The original total PR file count, omitted-file count, coverage percentage, and full warnings are unavailable; the corresponding metrics remain null. Counts are not invented from the number of stored file rows.
- Commit SHAs, diff snapshots, and numeric GitHub repository IDs were not saved. Matching repository/PR identity does not guarantee the same revision or analysis scope, and repository renames/transfers cannot be inferred. Finding counts alone do not measure review quality; developer verification is required.

A complete [synthetic response example](docs/comparison-response.example.json) was generated against an isolated in-memory database using the actual comparison service. It contains one synthetic OpenAI review with zero findings, unknown thinking/cost/PR totals, and explicit missing Anthropic/Gemini slots. It is documentation only and was never inserted into PostgreSQL.

Implementation files: `backend/comparison_schemas.py` defines the query/response contracts, `backend/review_comparison_service.py` assembles read-only results, `backend/review_repository.py` performs filtered window-function selection and eager reads, and `backend/main.py` exposes the route. The service reuses existing session/error handling and stored finding/file schemas. No provider SDK is used by the comparison service.

Verification: **150 backend tests passed**, including all previous 131. `backend/tests/test_review_comparison.py` covers three/partial provider availability, repository/PR isolation and casing, canonical versus legacy provider identity, latest completed review and UUID tie-breaking, zero/mixed-severity findings, partial/unknown coverage, known/missing usage and costs, validation, not-found/storage failures, unchanged history endpoints, SELECT-only execution, and forbidden upstream calls. The full suite was run with network connections blocked and dotenv loading disabled. The real PostgreSQL records, migrations, React code, and live-analysis settings were untouched.

## Google Gemini reviews (Step 11.4)

The official `google-genai==3.3.0` Python SDK is installed in the existing backend virtual environment. The default model is `gemini-3.6-flash`, verified in [Google's model documentation](https://ai.google.dev/gemini-api/docs/models/gemini-3.6-flash) as available with structured output support. It is a previous-generation model that remains available; the application does not silently substitute a newer model. [Google's SDK documentation](https://googleapis.github.io/python-genai/) documents Pydantic response schemas and async clients. The first separately approved live attempt returned HTTP 400. A second approved request using native JSON Schema reached HTTP 200 but stopped at MAX_TOKENS. A third, separately approved request with LOW thinking and a 3000-token cap completed successfully and saved a Gemini review. All live providers were disabled afterward.

### Gemini configuration

Keep the real `GEMINI_API_KEY` only in backend secret configuration. The existing `backend/.env` is unchanged, ignored, and untracked; `backend/.env.example` contains one empty key placeholder. OpenAI, Anthropic, and database credentials are preserved. No credential is sent to React or placed in a `VITE_` variable.

| Variable | Default | Boundary |
| --- | --- | --- |
| `GEMINI_API_KEY` | Unset | Backend only; needed for explicitly approved live use |
| `GEMINI_ANALYSIS_ENABLED` | `false` | Separate live gate; explicit approval required |
| `GEMINI_MODEL` | `gemini-3.6-flash` | Configurable model identifier, at most 100 characters |
| `GEMINI_MAX_FILES` | `2` | 1–10 files |
| `GEMINI_MAX_DIFF_CHARACTERS` | `5000` | 100–30000 total, with existing 10000 per-file limit |
| `GEMINI_MAX_OUTPUT_TOKENS` | `3000` | Combined thinking + visible output; 256–4000 tokens |
| `GEMINI_TIMEOUT_SECONDS` | `30` | Greater than 0, at most 60; overall deadline and HTTP timeout |
| `GEMINI_MAX_RETRIES` | `0` | Must be zero; SDK attempts explicitly set to 1 |

The backward-compatible `POST /api/reviews/analyze` request now accepts `provider: "gemini"` as well as `openai` and `claude`. Omitting the provider still selects OpenAI. The response keeps the existing provider-independent schema and saved-review `Location` header.

```json
{"url":"https://github.com/owner/repository/pull/123","provider":"gemini"}
```

Fetch a public PR on **New Review**, select **Google Gemini**, and explicitly press **Analyze with Google Gemini** only after approval and server-side enabling. Selection alone never starts a request. The result uses the existing summary, findings, token, skipped-file, and coverage components. **Open saved review** and History remain read-only and never run another analysis. Restart FastAPI after updating dependencies/code to load the new provider, keeping all live gates false until a test is separately approved.

**Approved naming decision:** PostgreSQL already permits `Gemini` but rejects `Google`. To honor the no-schema-change restriction, new reviews store `provider="Gemini"` and the actual API-returned model version; History and saved details display **Google Gemini**. This was explicitly approved instead of introducing a migration. Models, existing migrations, and existing database rows are unchanged. The same atomic persistence transaction stores findings, summary, coverage counts, analyzed/skipped files, and usage. Zero findings are valid; partial coverage retains the existing warnings/limitations.

### Gemini implementation and safeguards

- `backend/gemini_review_service.py`: isolated settings and async `models.generate_content` workflow, sending `ModelReview.model_json_schema()` through `response_json_schema` and validating returned JSON with the unchanged Pydantic model locally. Only one completed candidate is accepted. Blocked, truncated, malformed, missing-model, or unexpected tool responses fail safely.
- Shared preparation/prompt: eligible bounded public diffs only, with sensitive paths/content excluded. PR text is untrusted data. Descriptions, credentials, unrelated files, and private repositories are not submitted. Findings outside the analyzed files are discarded, and unreliable patch references are cleared; persistence retains the existing reliable new-file source-line conversion.
- Fixed Developer API destination `https://generativelanguage.googleapis.com`, explicit API version, API-key authentication, and explicit `vertexai=False`/`enterprise=False`. HTTP proxy inheritance and redirects are disabled for both HTTP clients. SDK/HTTP debug logging is suppressed. No credentials or upstream diagnostic bodies are returned to the browser.
- One HTTP attempt, one candidate, automatic function calling and automatic continuation disabled, and no tools, provider fallback, or multiple-model analysis. The existing single-worker concurrency guard and 15-second cooldown are shared by all three providers. Output tokens, submitted characters, files, and time are bounded. Thinking is explicitly LOW for the selected Gemini model.
- HTTP 429 rate/quota exhaustion returns a sanitized 429; credential/configuration/access errors return 503, timeouts return 504, and other upstream or malformed-response failures return 502. Database preflight occurs before a provider call. Atomic storage failures return the existing safe error and repeat-charge warning. No automatic retry is made.
- Usage preserves API prompt counts, adds reported reasoning tokens to candidate output tokens, and uses the API total when provided. Cached input is not double counted. Missing required usage is null instead of invented zeros; invalid counts are rejected. Persistence retains input/output totals under the existing schema. Token counts are not a monetary cost estimate.

Initial implementation verification: **124 backend tests**, including the previous 103, and **14 frontend API tests** passed. TypeScript checks and production build passed. Google SDK tests use mocked HTTP transports for findings, zero findings, malformed/blocked output, quota/errors, timeouts, token metadata, and one-attempt behavior. API tests cover provider isolation and database failures. Synthetic persistence tests use an in-memory database and rolled-back transactions; no real PostgreSQL records were created or modified during implementation. No provider requests or secret reads were made during implementation. Later separately approved live verification is recorded below.

Run backend tests with dotenv loading disabled and all live flags false:

```bash
cd "/Users/krenki/Desktop/Capstone/backend"
source .venv/bin/activate
PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false ANTHROPIC_ANALYSIS_ENABLED=false GEMINI_ANALYSIS_ENABLED=false python -B -m unittest discover -s tests -v
```

From `frontend/`, use the existing Node.js toolchain and run `npm test` and `npm run build`. No new frontend dependency or comparison dashboard was added. All provider calls in automated tests are mocked. Keep Gemini disabled until explicit approval for a controlled live test.

Separately approved live-test result: exactly one Gemini HTTP request was attempted against the synthetic public PR `krenares/ai-pr-review-test-cases#1`, using `gemini-3.6-flash`, at most two files, 5000 diff characters, 1500 output tokens, a 30-second timeout, and zero retries. Google returned HTTP 400, and the application returned a sanitized HTTP 503 configuration/credentials/model-access error. The exact provider rejection reason was not retained; authentication success, token usage, and billing status could not be confirmed. There was no retry or fallback. No Gemini review was saved, and all existing review/finding/file records retained their original content checksums. All three live-analysis gates were disabled again, backend health passed, and History still contained the two previous reviews. Another provider request requires new explicit approval.

### Offline investigation of the HTTP 400

The original provider error body, including its structured status, reason, and message, was not retained; only HTTP 400 and the sanitized application error are available. No project diagnostic log containing that body was found. HTTP 503 was the application's mapping of Google HTTP 400; it does not establish that credentials or model permissions caused the failure. No further provider request or credential inspection was used for this investigation.

Local capture of a mocked SDK 3.3.0 request identified a concrete compatibility risk: `response_schema=ModelReview` uses legacy `responseSchema` conversion and emits `additional_properties: false` at the root and finding objects. The installed SDK's legacy transformer treats additional properties as unsupported for the Developer API, but its truthiness check lets the `false` form pass through. An [issue in Google's SDK repository](https://github.com/googleapis/python-genai/issues/1815) reports the same serialized field producing HTTP 400. That issue concerns an older SDK; our local inspection confirms the field is still emitted by installed 3.3.0, not that the original server rejected it for this reason.

The minimal Gemini-only correction is `response_json_schema=ModelReview.model_json_schema()`, the native JSON Schema option shown in the [official SDK documentation](https://googleapis.github.io/python-genai/). Mocked wire inspection confirms it preserves `$defs`/`$ref`, `anyOf` for a nullable diff line, enums, required fields, and `additionalProperties: false` without legacy `Schema` conversion. The shared model and all local length/item/line validation remain unchanged. Google's [structured output guide](https://ai.google.dev/gemini-api/docs/structured-output) supports these JSON Schema constructs; it says string `minLength`/`maxLength` are ignored during decoding, so those bounds must still be enforced locally. They are not established as the cause of the 400.

The model ID, fixed Developer API destination/version, JSON MIME type, single candidate, output cap, and one-attempt retry setting match the documentation and installed SDK interface. No separate request-parameter defect was established. Schema transport is the strongest locally supported code-level suspect. However, Google's [error documentation](https://ai.google.dev/gemini-api/docs/api-errors) also describes HTTP 400 for malformed parameters and failed prerequisites such as disabled billing; authentication, account restrictions, model access, and billing were not verified. The actual production root cause therefore remains unconfirmed.

Offline regression verification passed all **126 backend tests** with network connections blocked. New tests simulate the reported legacy-field rejection, confirm the native JSON Schema request, and ensure local Pydantic validation still rejects excessive lengths, extra fields, too many findings, and invalid line numbers while accepting null line references. This validates request construction and safeguards, not acceptance by the real Google API. All live gates remain disabled. Restart the backend to load the correction before any separately approved future test; no new live test is authorized by this diagnosis.

### Thinking and generation-token adjustment

The second approved request used 379 input tokens, 1344 thinking tokens, and 139 visible response tokens, then stopped with `MAX_TOKENS` under the 1500-token generation cap. FastAPI rejected the incomplete result with HTTP 502 and did not save a review. No retry occurred. These observations are consistent with [Google's Generate Content thinking guide](https://ai.google.dev/gemini-api/docs/generate-content/thinking): `max_output_tokens` includes thinking and visible output together, and cutting the cap does not independently lower the thinking allocation.

The documented default thinking level for `gemini-3.6-flash` is medium. It supports minimal, low, medium, and high levels, but does not support a guaranteed full thinking-off mode. Minimal is described as near-off and may still think. The service therefore uses the supported `ThinkingConfig(thinking_level=ThinkingLevel.LOW)`, without setting a zero numeric thinking budget or assuming reasoning is disabled. LOW is a conservative reduced-reasoning setting for these small reviews; its actual token allocation and quality remain model-dependent.

The smallest configuration adjustment raises the default combined generation cap to **3000**, retains the **4000** hard ceiling and explicit environment overrides, and sets LOW thinking. No new thinking environment variable or model switch is introduced. SDK automatic continuation is explicitly false in addition to zero retries and disabled automatic function calling, so a continuation response cannot silently trigger another paid request. MAX_TOKENS, continuation, missing fields, and truncated JSON remain errors, never empty successful reviews.

Application input defaults remain two files and 5000 diff characters; the timeout remains 30 seconds, retries zero, and the shared lock/cooldown unchanged. For a next separately approved controlled test, retain the tighter **one file / 3000 diff characters**, with **LOW thinking / 3000 combined generation tokens / 30 seconds / zero retries / one request**. Existing explicit `GEMINI_MAX_OUTPUT_TOKENS=1500` settings are still honored; change the process configuration explicitly for an approved test. The ignored environment file was not read or edited for this adjustment. Restart FastAPI to load the new code before approved testing.

All **131 backend tests** passed with network access blocked. New regression cases cover the serialized LOW setting and cap, successful complete JSON with reasoning usage, MAX_TOKENS with both complete-looking and partial JSON, malformed STOP responses, disabled automatic continuation, and no database save after truncation. No new live requests, credential reads, schema/record changes, commits, or pushes were made. All live providers remain disabled. The adjustment gives JSON more room and requests less reasoning, but successful completion, actual token savings, and review quality cannot be established through mocks alone.

Subsequent separately approved live verification succeeded against `krenares/ai-pr-review-test-cases#1` with `gemini-3.6-flash`, LOW thinking, one file, at most 3000 diff characters, a 3000-token combined cap, a 30-second timeout, zero retries, and no continuation. The outgoing native JSON Schema, thinking setting, and limits were checked before sending. Exactly one provider request was made; Google and FastAPI returned HTTP 200 with finish reason STOP. The model analyzed one file and 231 diff characters without partial-coverage warnings and reported one Medium/Bug finding for the removed zero-count validation in `calculator.py`.

Reported usage was 379 input, 509 thinking, and 182 visible response tokens: 691 output tokens including thinking and 1070 total. The existing workflow saved a completed `Gemini` review with the actual model identifier, one finding, and one reviewed-file record. All pre-existing record checksums remained unchanged; History contained three saved reviews after the insert. The saved detail API verified findings/coverage/usage. All live providers were disabled immediately afterward. This is one observed successful bounded test, not a guarantee for larger PRs or of finding correctness; developer verification remains required. No further provider request, commit, or push was made.

## Claude reviews (Step 10.4)

Claude uses the official `anthropic==2.8.0` Python SDK and Messages API with `messages.parse(output_format=ModelReview)`. The SDK submits the structured JSON schema through `output_config.format` and validates the result locally. The default model is `claude-haiku-5-5`; structured output/model support was checked against [Anthropic's structured output documentation](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), the [Haiku 5.5 migration guide](https://platform.claude.com/docs/en/models/haiku-5-5/migration-guide), and the [official Python SDK example](https://github.com/anthropics/anthropic-sdk-python/blob/main/examples/structured_outputs.py). Live model/account access has not been tested. Thinking is disabled for this bounded review workflow, and no tools or sampling controls are supplied.

### Configuration and usage

The backend loads configuration through its existing dotenv loader without overriding process variables. Keep the actual `ANTHROPIC_API_KEY` only in the ignored backend environment file or secure server-side storage. The example key entry remains empty. No key goes into React or a `VITE_` variable. Existing OpenAI and database credentials are preserved.

| Variable | Default | Boundary |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | Unset | Required server-side only for approved live use |
| `ANTHROPIC_ANALYSIS_ENABLED` | `false` | Explicit approval is required before enabling |
| `ANTHROPIC_MODEL` | `claude-haiku-5-5` | Configurable model identifier, at most 100 characters |
| `ANTHROPIC_MAX_FILES` | `2` | 1–10 files |
| `ANTHROPIC_MAX_DIFF_CHARACTERS` | `5000` | 100–30000 total; existing 10000 per-file cap also applies |
| `ANTHROPIC_MAX_OUTPUT_TOKENS` | `1500` | 256–4000 output tokens |
| `ANTHROPIC_TIMEOUT_SECONDS` | `30` | Greater than 0, at most 60; overall deadline and HTTP timeout |
| `ANTHROPIC_MAX_RETRIES` | `0` | Must be zero; automatic provider retries are disabled |

The existing endpoint accepts an optional provider field:

```json
{"url":"https://github.com/owner/repository/pull/123","provider":"claude"}
```

Omitting `provider`, or setting it to `openai`, retains the OpenAI workflow and response contract. Step 11 also supports `gemini`; unsupported values return 422. There is no automatic fallback or request to a second provider. Each provider's enabled flag is independent. Disabled providers fail before GitHub retrieval, database preflight, or provider client creation.

After migration approval and separate approval for a paid test, restart the backend with the selected provider enabled for that process only. Fetch a public PR on **New Review**, choose **OpenAI** or **Claude (Anthropic)**, and press the named analysis button. Choosing a provider does not submit a request. Provider selection is locked while loading and after success for that fetched result, preserving the existing protection against accidental repeats. Results reuse the same findings/coverage components and link to their persisted detail page. History displays the canonical `Anthropic` provider value and actual model returned by the API. Reading history never triggers a provider call.

### Required constraint migration

The initial PostgreSQL check constraint rejects `provider='Anthropic'`; storing the required canonical name is impossible under migration 0001. Migration `0002_anthropic_provider.py` therefore changes only `ck_reviews_provider` to allow `OpenAI`, `Anthropic`, legacy `Claude`, and `Gemini`. It adds no tables or columns and does not update/delete review records. It was applied with explicit approval to the verified local PostgreSQL 18 application database on port 5433. Existing record counts and content checksums were unchanged, and Alembic reported no schema drift. Other environments still require explicit approval and target verification before applying it.

Preview without a connection or credentials:

```bash
cd "/Users/krenki/Desktop/Capstone/backend"
source .venv/bin/activate
python -m alembic upgrade 0001_initial_schema:0002_anthropic_provider --sql
```

Only after explicit migration approval and target verification, apply with `python -m alembic upgrade head`. The usual exact database/role/localhost/port checks still run. The downgrade restores the old constraint; if Anthropic records exist, PostgreSQL rejects the downgrade transactionally rather than deleting or relabeling them. Do not downgrade without separate approval.

Claude database preflight requires revision 0002 and prevents a paid request while that migration is pending. OpenAI remains compatible with revisions 0001 and 0002. Automated persistence checks use synthetic data in an in-memory database with rollback. Real PostgreSQL Claude persistence also passed the separately approved single live test below; pre-existing rows retained their original content checksums.

### Architecture, security, and verification

- `backend/review_common.py`: shared untrusted-code prompt, bounded diff preparation, sensitive-file/content exclusions, analysis errors, and process-local lock/cooldown. Existing OpenAI imports remain compatible.
- `backend/claude_review_service.py`: separate opt-in settings, fixed `https://api.anthropic.com/v1/messages` destination, structured parsing, timeout/retry controls, output filtering, and sanitized failures. HTTP proxy inheritance and redirects are disabled. SDK/HTTP debug logging is suppressed.
- `backend/main.py` and `review_schemas.py`: validated provider dispatch using the existing endpoint and response shape. One common concurrency guard covers both providers, with a 15-second cooldown; use one Uvicorn worker. GitHub retrieval still rejects private repositories, and only bounded eligible public patches are submitted. Descriptions and unrelated files are excluded.
- Existing repository/persistence service: one atomic transaction stores the summary, provider/model, usage, reliable source line references, findings, and analyzed/skipped file records. Zero findings are valid. Existing schema limitations for very long paths, unavailable diffs, and unretrieved filenames remain explicitly marked partial.
- Token mapping sums uncached, cache-creation, and cache-read input tokens and preserves output tokens. The common response reports input/output/total; current persistence stores input/output, not a cache-price breakdown. Unknown usage remains null. No monetary cost is fabricated from token counts.
- Provider failures, refusal/output limits, invalid schema, and credential-like output return safe errors and do not trigger another provider or an automatic retry. After-provider storage failures retain the existing charge warning. Developer verification is required for every finding.

Verification passed: **103 backend tests** (including the existing 80) and **12 frontend API tests**, TypeScript checks, and production build. New tests use the actual Anthropic SDK parser with mocked HTTP transport for findings, empty/malformed/refused output, failures/timeouts, no retries, token/cache usage, limits, and sensitive-output filtering. Endpoint tests cover isolated provider dispatch, default OpenAI compatibility, a shared guard, and migration preflight. Synthetic persistence tests cover canonical provider/model mapping, files/skips, zero findings, and rollback. No real provider requests or existing database-record changes were made.

Run backend tests offline from `backend/`:

```bash
PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false ANTHROPIC_ANALYSIS_ENABLED=false python -B -m unittest discover -s tests -v
```

From `frontend/`, using the existing local Node.js toolchain, run `npm test` and `npm run build`. No new frontend dependency is needed. Gemini is described above; AI comparison remains unimplemented. Keep live Claude analysis disabled until explicit approval for a controlled paid test.

One separately approved live Claude test completed against `krenares/ai-pr-review-test-cases#1`, with a hard one-request transport cap and no retries. Model `claude-haiku-5-5` analyzed one file and 231 diff characters, using 1426 input and 307 output tokens (1733 total). It reported one Medium/Bug finding for removal of the zero-count guard in `calculator.py`, recommending restoration of the `ValueError` validation before division. The result is marked partial and its diff-line reference is null, so the developer must verify the location and recommendation. The existing endpoint saved the completed review as `Anthropic`, with one finding and one reviewed-file record. History/detail APIs verified its model and usage; total saved reviews increased from one to two, and all pre-existing records were unchanged. Both live-analysis gates were disabled again afterward, backend health returned HTTP 200, and no further AI request was made.

## Planned technology stack

| Component | Technology |
| --- | --- |
| Backend | Python with FastAPI |
| Frontend | React with TypeScript |
| Database | PostgreSQL |
| Integration | GitHub REST API |
| Code quality | Static analysis (tools to be selected) |
| AI providers | OpenAI, Anthropic Claude, and Google Gemini |

## Project structure

```text
backend/   FastAPI endpoints, services, SQLAlchemy models, migrations, and tests
frontend/  React + TypeScript dashboard with Vite and React Router
docs/      Project requirements, design, and evaluation documentation
```

## Roadmap

1. Define requirements, project scope, architecture, and evaluation criteria.
2. Set up the FastAPI backend, React frontend, and PostgreSQL data model.
3. Integrate the GitHub REST API to retrieve pull requests and code changes.
4. Add static analysis and integrations with the planned AI providers.
5. Present review findings and software quality insights in the web interface.
6. Evaluate review usefulness and accuracy, test the system, and document results.

## Current status

The FastAPI backend provides health checks, public GitHub PR retrieval, and an opt-in `POST /api/reviews/analyze` endpoint supporting OpenAI, Anthropic Claude, and Google Gemini. All providers are disabled by default and require an explicit manual analysis action. OpenAI and Claude have passed approved bounded live tests; Gemini is verified with mocks only. Completed analyses save to PostgreSQL, and React provides paginated Review History and saved-review detail pages. The Anthropic provider-constraint migration is applied locally; Gemini needs no schema changes under the approved naming decision above. AI comparison, authentication, and static analysis are not implemented.

## Start the backend on macOS

Prerequisite: Python 3.10 or newer available as `python3` (initially verified with Python 3.13.2).

In Terminal, navigate to the project and activate the backend virtual environment:

```bash
cd "/Users/krenki/Desktop/Capstone/backend"
source .venv/bin/activate
```

The virtual environment has already been created for this working copy. For a fresh clone, create it before activating:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Install the backend dependencies inside the activated environment, then start the development server:

```bash
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

In a second Terminal window, verify the health endpoint:

```bash
curl -i http://127.0.0.1:8000/health
```

Expected result: HTTP `200 OK` and the JSON body `{"status":"ok"}`. Interactive API documentation is available at <http://127.0.0.1:8000/docs> while the server is running.

Press `Control+C` in the server terminal to stop it. Run `deactivate` to leave the virtual environment.

`requirements.txt` lists FastAPI, Uvicorn, HTTPX (GitHub requests), python-dotenv (backend configuration), the official OpenAI and Anthropic Python SDKs, SQLAlchemy 2.x, Alembic, and psycopg 3 with its binary distribution. Their required supporting packages are installed automatically. The `.venv/` directory is excluded from Git. No separate test framework is required; backend tests use Python's built-in `unittest`.

## PostgreSQL persistence foundation

Local development uses PostgreSQL 18 on `127.0.0.1:5433`, database `pr_review_assistant`, and application role `pr_review_app`. The separate PostgreSQL 14 server on port 5432 is outside this project's database setup. The application role owns its database but has no superuser, CREATEDB, or CREATEROLE privileges. Database/user provisioning is separate from Alembic; migrations create only application tables and migration metadata in the existing database.

`DATABASE_URL` is already configured in the ignored `backend/.env`. For a new environment, securely supply a PostgreSQL connection URL for the dedicated role/database through backend environment configuration. Never put the real URL in commands, documentation, frontend settings, or Git. `backend/.env.example` contains only a blank `DATABASE_URL=` placeholder. Existing credentials must be preserved. No additional API credentials are needed for migrations.

### Database files and design

- `backend/database.py`: reads only `DATABASE_URL` from the local dotenv file when needed, preferring the process environment. It honors `PYTHON_DOTENV_DISABLED=1`. Engine creation is lazy, SQL logging is disabled, bound parameters are hidden, connections time out after five seconds, and statements time out after ten seconds. The pool is bounded to five connections. Database helpers and migration commands report sanitized failures rather than original provider errors.
- `backend/models.py`: SQLAlchemy typed declarative models with UUID keys, named constraints, and timezone-aware timestamps. PostgreSQL sessions use UTC. No extension installation is required for UUID generation on PostgreSQL 18.
- `backend/alembic.ini`, `backend/alembic/env.py`, and `backend/alembic/script.py.mako`: migration configuration without a stored connection URL. Online migrations validate both configuration and actual server identity (local PostgreSQL 18, database, role, and port 5433) before executing DDL. URL query overrides are rejected. Offline SQL generation requires no credentials or connection.
- `backend/alembic/versions/0001_initial_schema_create_review_persistence_tables.py`: initial schema migration, generated against the empty database using a read-only transaction and reviewed before application.
- `backend/tests/test_database.py`: offline tests for configuration safety, server identity checks, model constraints, zero-findings reviews, relationships, rollback, delete cascades, and offline migration SQL.

`reviews` stores PR identity, provider/model, summary/status, optional token counts, coverage, partial-analysis flag, and creation time. The initial migration permits `OpenAI`, `Claude`, or `Gemini`. Migration `0002_anthropic_provider` adds `Anthropic`, the canonical stored provider for new Claude reviews, while retaining all legacy values without rewriting records. Status is `pending`, `completed`, or `failed`; completed reviews require a summary, while pending/failed reviews may have no summary. Unknown token counts are null rather than invented zeros.

`findings` stores the file, severity/category, explanation, recommendation, and an optional positive line number. A review may have zero findings. `reviewed_files` stores one row per review/path and whether that file was analyzed; skipped files must include a reason. Both child tables reference `reviews` with `ON DELETE CASCADE`; ORM relationships also delete orphaned children. Indexes cover review creation time, repository/PR lookup, finding review/severity, and unique review/file lookup. Check constraints reject invalid enums, negative counts, and empty required content.

The persistence field `recommendation` maps from the API's `recommended_fix`. The API's `diff_line` is an offset in a unified patch, not a source-file line number. The persistence service resolves added-line positions using diff hunk headers and stores the corresponding new-file `line_number`. Deleted lines, missing patches, and unreliable positions remain null because the current schema does not record old/new sides. The analysis response still returns its original diff position.

`session_scope()` provides a fresh session and closes it on exit. Callers must explicitly commit; uncommitted work is rolled back when the session closes. `get_db_session()` is available for future FastAPI dependency injection but is not used by current endpoints. Startup does not create tables or require the database to be online. Keep SQLAlchemy/psycopg debug logging off, never log connection URLs or raw database exceptions, and report only `DatabaseError` messages at application boundaries.

### Migration workflow

From the backend virtual environment:

```bash
cd "/Users/krenki/Desktop/Capstone/backend"
source .venv/bin/activate
python -m alembic heads
python -m alembic upgrade head --sql
```

The second command previews SQL without touching PostgreSQL. **Obtain explicit approval before applying the initial migration.** After approval, verify the expected local database is still the target and run:

```bash
python -m alembic upgrade head
python -m alembic current
python -m alembic check
```

The initial upgrade creates `reviews`, `findings`, `reviewed_files`, and Alembic's `alembic_version` table. It does not insert review records or alter unrelated databases. Stop if an unexpected table, migration revision, or schema conflict is present. Do not use `Base.metadata.create_all()` against the real database; schema changes belong in reviewed migrations. Do not run a downgrade against valuable data without separate approval because it deletes the application tables.

After the initial schema is established, future model changes can be prepared with `python -m alembic revision --autogenerate -m "Describe schema change"`. Always inspect the generated operations, validate the target, and obtain approval before applying them. Autogeneration is a starting point, not a substitute for migration review.

Run the full offline backend suite with dotenv loading disabled and live AI analysis off:

```bash
PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false python -B -m unittest discover -s tests -v
```

The database tests use in-memory SQLite and synthetic configuration, never the real PostgreSQL credentials. Existing GitHub/OpenAI tests use mocked upstream responses. Real PostgreSQL verification is separate and must follow migration approval: inspect the migrated constraints/indexes, exercise synthetic parent/child records and a zero-findings review inside a transaction, then roll it back so no sample reviews remain.

Local Step 9.4 verification: migration `0001_initial_schema` was applied with explicit approval. The four expected tables, UUID primary keys, foreign keys, constraints, indexes, application-role ownership/access, and UTC sessions were verified. Alembic reported no schema drift. Synthetic insert/read, zero-findings, relationships, and database delete-cascade checks passed inside a rolled-back transaction; all three application tables remained empty afterward. The offline backend suite passed all 61 tests, including the existing 47 GitHub/OpenAI tests and 14 database tests. Connection-error handling is tested with mocked failures so credentials are never included in diagnostics.

### Saving and retrieving reviews (Step 9.5)

`POST /api/reviews/analyze` keeps its existing request, successful response body, and HTTP 200 status. After server-side GitHub retrieval and patch validation, a short database preflight verifies the target, migration revision, and required tables before any OpenAI request. No database connection remains checked out while waiting for OpenAI. A successful provider result is saved with all findings and known analyzed/skipped files in one transaction, then the existing JSON response is returned with a `Location: /api/reviews/<uuid>` header identifying the saved review. Zero-findings reviews are saved normally. There are no automatic provider or persistence retries.

GitHub retrieval, invalid patches, disabled analysis, provider errors, and the existing concurrency guard/cooldown retain their behavior. A database preflight failure returns a sanitized HTTP 503 without calling OpenAI. If the database fails after the provider finishes, the write rolls back and the endpoint returns HTTP 503 explaining that analysis completed but could not be saved. Repeating that analysis could incur another charge; do not automatically retry it. Failed provider calls do not create completed or placeholder review records. Health checks and PR retrieval remain independent of database availability.

- `backend/review_repository.py`: session-bound insert/flush and bounded, ordered read queries. It never commits. Detail reads eagerly load findings/files before the session closes.
- `backend/review_persistence_service.py`: maps validated analysis results, owns commit boundaries, and returns detached Pydantic history responses. PostgreSQL operations run in FastAPI's thread pool rather than blocking the asynchronous analysis handler.
- `backend/persistence_schemas.py`: typed list/detail responses, separate from the existing analysis contract.
- `backend/tests/test_review_persistence.py`: offline transaction and endpoint tests. Existing OpenAI endpoint tests override storage to preserve their assertions without accessing a real database.

Read saved reviews without triggering GitHub or AI requests:

```bash
curl -i 'http://127.0.0.1:8000/api/reviews?limit=20&offset=0'
# Replace <uuid> with an id from the list or the analysis Location header:
curl -i 'http://127.0.0.1:8000/api/reviews/<uuid>'
```

The list response contains `items`, `total`, `limit`, and `offset`, ordered by newest creation time and then UUID. Limits are 1–100 (default 20); offsets are 0–100000 (default 0). List items contain review metadata, summary, coverage counts, and available input/output token usage; detail responses add findings, reviewed files, and the developer-verification disclaimer. Invalid UUIDs/pagination return 422, missing reviews return 404, and unavailable storage returns a sanitized 503. These local development APIs have no authentication yet; continue binding the backend to loopback.

Only completed review metadata and recommendations are stored, not raw patches, PR descriptions, or credentials. Missing provider token usage stays null. Unretrieved filenames cannot be invented, so incomplete coverage is preserved through `is_partial`. Skipped paths exceeding the existing 512-character storage limit are omitted rather than shortened; such a review is marked partial. Full original warnings and patch-position references remain in the immediate analysis response and are not reconstructed from history.

No new dependencies or schema migrations were needed for Step 9.5, and React remains unchanged. All 79 backend tests passed with network access blocked, including the prior 61 tests. An additional real PostgreSQL 18 service check covered save/get/list, findings/files, zero-findings reviews, and rollback after a constraint failure. It used an outer transaction with session savepoints and rolled back afterward, leaving application table counts unchanged. No live AI requests were made.

## Start the frontend on macOS

Use Node.js 22.12 or newer in the Node.js 22 release line, or Node.js 24 or newer, with npm. The default Node.js on this machine was too old, so this working copy includes an ignored, project-local Node.js 22 and npm toolchain under `frontend/.tools/`. No system Node.js installation was changed.

In a new Terminal window:

```bash
cd "/Users/krenki/Desktop/Capstone/frontend"
export PATH="$PWD/.tools/node_modules/node/bin:$PWD/.tools/node_modules/.bin:$PATH"
node --version
npm --version
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open <http://127.0.0.1:5173> in your browser; it redirects to `/dashboard`. Press `Control+C` to stop the frontend. Run the backend in a separate Terminal window using the instructions above to see **Backend Connected** on Dashboard and Settings. Application navigation and informational pages remain usable when the backend is unavailable.

For a fresh clone, first use a compatible Node.js and npm installation, then run the following from `frontend/` (the `export PATH` command above is only needed for this working copy's local toolchain):

```bash
npm ci --cache .npm-cache
```

Dependencies are already installed in this working copy. `npm ci` recreates them from `package-lock.json` when needed. Both `node_modules/` and the project-local npm cache are ignored by Git.

Verify TypeScript and create a production build:

```bash
npm run build
```

This checks types with `tsc --noEmit` and writes Vite's production output to the ignored `frontend/dist/` directory. To inspect that build locally:

```bash
npm run preview -- --host 127.0.0.1 --port 4173 --strictPort
```

Open <http://127.0.0.1:4173>. This preview command requires a successful build first. The current backend CORS configuration permits frontend development origins on port 5173 only; connection checks from the default preview port 4173 will show **Backend Unavailable**. To check the production bundle against the backend, stop the Vite development server and use `npm run preview -- --host 127.0.0.1 --port 5173 --strictPort` instead.

## Run both applications locally

With dependencies already installed, use two Terminal windows:

**Terminal 1 — backend:**

```bash
cd "/Users/krenki/Desktop/Capstone/backend"
source .venv/bin/activate
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 — frontend:**

```bash
cd "/Users/krenki/Desktop/Capstone/frontend"
export PATH="$PWD/.tools/node_modules/node/bin:$PWD/.tools/node_modules/.bin:$PATH"
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open <http://127.0.0.1:5173>. The indicator initially displays **Checking backend connection…**, then **Backend Connected** after a successful health response. FastAPI allows browser requests from `http://127.0.0.1:5173` and `http://localhost:5173` using its built-in CORS middleware.

The browser's Fetch API sends `GET /health`. A successful HTTP response with a JSON object containing `"status": "ok"` is required. Network errors, HTTP errors, invalid/unexpected JSON, and requests taking longer than five seconds display **Backend Unavailable**. This is a page-load check, not continuous monitoring: reload the page after stopping or restarting the backend to check again.

To verify the failure state manually, stop the backend with `Control+C` in Terminal 1, then reload Dashboard or Settings. Restart the backend with the same command and reload again to confirm recovery. Stop each application with `Control+C` in its own terminal when finished.

### Backend URL configuration

`VITE_API_BASE_URL` defaults to `http://127.0.0.1:8000` when unset or blank. To set it explicitly, copy the example from the `frontend/` directory:

```bash
cp .env.example .env.local
```

Edit `frontend/.env.local` as needed:

```dotenv
VITE_API_BASE_URL=http://127.0.0.1:8000
```

The URL is the API base address; the frontend appends `/health`. `.env.local` is ignored by Git, while `.env.example` is tracked. Restart Vite after changing the value; production builds embed the value at build time, so rebuild to change it. Vite exposes `VITE_` variables to the browser; this setting is for a public URL, never a secret. See [Vite environment variable documentation](https://vite.dev/guide/env-and-mode).

### Frontend files

- `src/main.tsx`: mounts React into the HTML page.
- `src/App.tsx`: declares the application routes and root redirect.
- `src/layouts/DashboardLayout.tsx`: provides the shared sidebar, page header, main area, and responsive navigation.
- `src/navigation.ts`: lists navigation items and the application name.
- `src/pages/`: contains the five route-level pages.
- `src/components/EmptyState.tsx` and `Icon.tsx`: reusable empty-state presentation and small inline SVG icons.
- `src/components/BackendStatus.tsx`: manages loading, connected, and unavailable states with request cleanup and a timeout.
- `src/api/health.ts`: reads the backend base URL, fetches `/health`, and validates the response.
- `src/vite-env.d.ts`: types the optional `VITE_API_BASE_URL` variable.
- `.env.example`: documents the local backend URL.
- `src/index.css`: provides shared base, backend status, and PR Explorer styles.
- `src/dashboard.css`: styles the responsive dashboard layout and page content using plain CSS.
- `index.html`: defines the browser title, description, and React mounting element.
- `vite.config.ts`: enables React support in Vite.
- `tsconfig.json`: enables strict TypeScript checking.
- `package.json`: defines dependencies and development/build/preview commands.
- `package-lock.json`: records the dependency versions installed by npm.

Runtime dependencies are `react`, `react-dom`, and `react-router`. Development dependencies are `vite`, `@vitejs/plugin-react`, `typescript`, `@types/react`, and `@types/react-dom`. React Router is the only dependency added for Step 7; no UI component library is used.

## Pull Request Explorer

Start both applications as described above and open **New Review** at <http://127.0.0.1:5173/reviews/new>. Enter a public GitHub pull request URL and select **Fetch Pull Request**. A verified example is <https://github.com/psf/requests/pull/7636>. Expand **View diff** under a changed file to inspect its patch.

The backend validates the submitted URL with Pydantic and Python URL parsing, extracts the owner/repository/number, and constructs requests to `https://api.github.com`. It does not fetch the submitted URL or follow redirects. Accepted URLs have exactly the `github.com` host, HTTPS, and `/owner/repository/pull/positive-number` path (an optional trailing slash is allowed). Credentials, explicit ports, queries, fragments, and extra path segments are rejected. Private repositories are rejected even if the optional server token has access to them.

### API usage

```bash
curl -i -X POST http://127.0.0.1:8000/api/pull-requests/fetch \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://github.com/psf/requests/pull/7636"}'
```

The response contains `repository`, `number`, `title`, `description`, `author`, `state`, `source_branch`, `target_branch`, `changed_files`, `additions`, `deletions`, `files`, `files_omitted`, `incomplete`, and `warnings`. `state` is GitHub's `open` or `closed` value (merged PRs are reported as closed). Each file contains `filename`, `status`, `additions`, `deletions`, nullable `patch`, and `patch_status` (`available`, `unavailable`, `truncated`, or `omitted`). Missing descriptions are null; deleted authors are shown as `[deleted]`.

Error responses use FastAPI's `detail` field:

| HTTP status | Meaning |
| --- | --- |
| 422 | Invalid or missing pull request URL |
| 404 | Public repository or pull request not found |
| 403 | Access denied or private repository unsupported |
| 429 | GitHub primary or secondary rate limit; wait before retrying |
| 502 | Upstream/network/data error or rejected server token |
| 503 | Invalid server timeout configuration |
| 504 | GitHub request timed out |

If metadata succeeds but file retrieval fails, the API returns HTTP 200 with the metadata, any files already retrieved, `incomplete: true`, and explanatory warnings. The frontend displays those warnings prominently. No automatic retries are performed.

### Backend environment configuration

Public repositories work without authentication. The backend reads these environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `GITHUB_TOKEN` | Unset | Optional server-side token for authenticated public GitHub requests |
| `GITHUB_REQUEST_TIMEOUT_SECONDS` | `10` | HTTPX timeout per GitHub request phase; greater than 0 and at most 30 seconds |

The backend uses `python-dotenv` to load `backend/.env` automatically at startup without overriding existing process environment variables. Enter local secrets only in this ignored file; keep `.env.example` blank. Restart the backend after editing `.env`. If you prefer `.env.local`, it must still be exported manually: from `backend/`, optionally copy `.env.example` to `.env.local`, edit it, and export its settings before starting Uvicorn:

```bash
cp .env.example .env.local
# Edit .env.local locally if needed, then export its settings:
set -a
source .env.local
set +a
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Restart the backend after changing environment configuration. Only source your own trusted local settings file. `.env.local` stays ignored by Git. Keep `GITHUB_TOKEN` in the backend environment; never place it in a frontend `VITE_` variable. Tokens and upstream error bodies are not included in application responses or application logs. GitHub CLI authentication is separate and is not automatically used by the backend.

### MVP retrieval limits

- Up to **200 files**, fetched in pages of 100 (at most two file-list requests plus one PR metadata request).
- Up to **20,000 characters per patch** and **200,000 characters total** across returned patches. These limits count Python string characters, not bytes.
- Omitted files are counted in `files_omitted`. Missing, shortened, or budget-omitted patches have an explicit `patch_status`; `warnings` explain incomplete results.
- GitHub may omit patches for binary or large files or return an already shortened patch without a machine-readable truncation flag. `available` means a patch was supplied and retained, not a guarantee of full diff completeness. See [GitHub's pull request API documentation](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files).
- Pagination is not a snapshot; a PR edited during retrieval can yield incomplete results. Duplicate files are deduplicated and reported with a warning.
- The frontend cancels a stalled overall request after 120 seconds and displays an error. Descriptions and patches render as plain text; retrieved HTML is not executed.

### Tests and verification

From `backend/`, using the existing virtual environment:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Tests use mocked GitHub HTTP responses and do not need a token or network access. They cover strict URL validation, typed response mapping, public-only enforcement, pagination, file/patch limits, partial failures, missing patches, rate limits, timeouts, redirects, malformed upstream responses, endpoint status codes, and CORS preflight for JSON POST requests. Only HTTPX was added as a direct backend dependency; no frontend dependencies were added.

From `frontend/`, with the compatible Node.js toolchain on your PATH:

```bash
npm run build
```

Live verification for Step 6 retrieved `psf/requests#7636` without a token, returned its two changed files and patches, and displayed the metadata and expandable diffs in React. Invalid-host URLs returned 422; a nonexistent PR number returned 404. Browser loading, success, and error states were checked.

### Feature organization

- `backend/schemas.py`: URL validation and Pydantic API response contracts.
- `backend/github_service.py`: configuration, GitHub HTTP requests, error translation, pagination, and bounded response mapping.
- `backend/main.py`: thin endpoint and local CORS configuration for GET and POST.
- `backend/tests/test_pull_requests.py`: focused mocked backend tests.
- `backend/.env.example`: optional backend configuration template without credentials.
- `frontend/src/api/config.ts`: shared backend base URL for health checks and PR retrieval.
- `frontend/src/api/pullRequests.ts`: matching TypeScript response types and Fetch API wrapper.
- `frontend/src/components/PullRequestExplorer.tsx`: form, request state, PR metadata, warnings, and expandable diffs.

## Review History interface (Step 9.6)

Start PostgreSQL 18 on port 5433, FastAPI, and Vite using the existing instructions. Restart FastAPI after this update so the additive finding-count response and CORS `Location` exposure are loaded. No database migration or new dependency installation is required.

1. Open **Review History** at <http://127.0.0.1:5173/reviews/history>.
2. Saved reviews show repository/PR, provider/model, summary, real finding count, status, and local timestamp with timezone. If PostgreSQL contains no reviews, the page shows **No saved reviews yet**; fetching a PR alone does not create history.
3. Use **Previous** and **Next** to browse ten reviews per page. The browser URL keeps the backend offset (for example, `/reviews/history?offset=10`), so back/forward and refresh retain pagination. The existing API offset maximum of 100000 is respected.
4. Select a repository/PR link to open `/reviews/history/<uuid>`. Expand findings for severity, category, source line when known, explanation, and recommended fix. The page also shows the saved summary, provider/model, file coverage/skip reasons, partial-analysis warning, and available input/output token usage. Unknown usage is **Not provided**, not zero.
5. Bookmark, refresh, or directly open a saved-review URL. These pages use only `GET /api/reviews` and `GET /api/reviews/{id}`; they never trigger GitHub retrieval or an AI call. **Refresh** reloads saved data only. Missing reviews, unavailable storage, and failed/timed-out reads have explicit states and retry controls.

After a separately approved manual analysis succeeds, **Open saved review** uses the backend's `Location` header. FastAPI exposes this header through CORS to the two existing local React origins. Only the expected internal UUID path is converted into a React link. If the header is missing or invalid, the UI links to History without claiming that analysis should be repeated. History browsing does not require live OpenAI analysis to be enabled.

The list API now includes an additive `finding_count` on each item. Counts are aggregated for the requested page in one database query; the frontend does not fetch every review detail to calculate them. No database tables, migrations, or existing analysis JSON fields changed. Detail responses retain their existing contract; the UI uses `findings.length` there. Retrieved text is rendered as text, not HTML.

History displays stored records only. Raw patches, full original warnings, PR titles/descriptions, and old-side diff locations are not stored in the current schema and cannot be reconstructed. Partial coverage is labeled. Existing metrics and other dashboard pages remain unchanged.

From `frontend/`, with the project-local Node.js toolchain on `PATH`, verify:

```bash
npm test
npm run build
```

The ten frontend API tests use synthetic fixtures and mocked Fetch responses, never production records or live AI calls. They cover pagination/empty results, direct detail GETs, zero findings, malformed responses, safe errors, and saved links. The tests use Node's built-in test runner, TypeScript stripping (Node 22.13+), and experimental VM modules; warning messages about those built-in APIs are expected. No testing library was installed. `npm run build` includes the TypeScript check.

Step 9.6 verification: all 80 backend tests and ten frontend API tests passed, and the production build passed. Read-only local checks confirmed backend health, PostgreSQL history (zero saved reviews at verification time), CORS header exposure, and missing-review 404 behavior. Vite served history and direct detail paths successfully. Interactive browser rendering was not automated; manually check loading/error behavior, navigation, and narrow-screen layout before presentation. No AI requests or database writes were made during this step.

## Dashboard navigation

| Route | Page | Current functionality |
| --- | --- | --- |
| `/dashboard` | Dashboard | Welcome, real capability availability, backend status, and an action to start a new review |
| `/reviews/new` | New Review | Existing public GitHub PR retrieval, metadata, file lists, diffs, and incomplete-data warnings |
| `/reviews/history` | Review History | Paginated saved reviews with real finding counts and loading/empty/error states |
| `/reviews/history/:reviewId` | Saved Review | Saved summary, findings, file coverage, and token usage; no new analysis |
| `/comparison` | AI Comparison | Planned OpenAI, Claude, and Gemini comparisons; no provider connections or result data |
| `/settings` | Settings | Application information, backend status, and the configured API base URL |

`/` redirects to `/dashboard` without adding an extra browser history entry. Unrecognized routes display a Page not found state with a dashboard link. React Router's `BrowserRouter`, `Routes`, nested `Outlet`, `Link`, and `NavLink` provide client-side navigation and active-link highlighting. Browser back/forward navigation is supported; page titles and heading focus update on route changes.

The desktop sidebar can collapse to labeled icon links (accessible names remain available). Below 900px, a menu button reveals an in-flow navigation menu, which closes after a route change. Narrow screens stack dashboard cards and PR form controls vertically. No UI framework or icon package was added.

The **Total Reviews**, **Findings Detected**, and **AI Models Available** dashboard cards intentionally show **Not available yet**. There are no mock counts, findings, completed reviews, or AI outputs. The New Review page reuses the existing `PullRequestExplorer` component. PR form/results are temporary page state and reset when leaving the route or refreshing. Completed analyses persist server-side and can be reopened through Review History; no browser persistence is implemented.

Settings shows the API base address from the shared API configuration. Embedded URL credentials, query parameters, and fragments are excluded from its display. Backend tokens are never read by the frontend. Settings is informational; it does not modify accounts, authentication, or configuration.

### Frontend structure

```text
frontend/src/
  main.tsx                      BrowserRouter and React entry point
  App.tsx                       Nested routes and redirects
  navigation.ts                 Navigation metadata and application name
  layouts/
    DashboardLayout.tsx         Shared application shell
  pages/
    DashboardPage.tsx
    NewReviewPage.tsx
    ReviewHistoryPage.tsx
    ReviewDetailPage.tsx         Direct saved-review route
    ComparisonPage.tsx
    SettingsPage.tsx
  components/
    BackendStatus.tsx           Existing health connection indicator
    PullRequestExplorer.tsx     Existing PR Explorer, unchanged in Step 7
    ReviewAnalysis.tsx          Provider selection, explicit analysis action, and saved-review link
    ReviewTimestamp.tsx         Local timestamp with timezone
    EmptyState.tsx
    Icon.tsx
  api/
    config.ts                   Shared base URL
    health.ts                   Existing health request
    pullRequests.ts             Existing GitHub PR request and response types
    reviews.ts                  Manual analysis and Location header handling
    reviewHistory.ts            Typed, validated read-only history requests
  hooks/
    useHistoryResource.ts       Loading/errors, refresh, and abort cleanup
  index.css                     Shared and PR styles
  dashboard.css                 Dashboard and responsive page styles
  vite-env.d.ts                 Frontend environment variable typing
```

### Route refresh and verification

Vite's development server and `npm run preview` support direct visits and refreshes on these routes. A future static deployment must rewrite application routes to `index.html` so BrowserRouter can handle them; no production hosting changes are included in this step. The existing backend CORS origins and preview-port guidance above still apply.

To verify manually, open all five routes, click the sidebar links, try browser Back/Forward, and refresh a nested route. Collapse/expand the desktop sidebar. At a mobile width, use **Open navigation** to change pages and confirm the menu closes. On New Review, fetch the public example above and expand a diff. Confirm **Backend Connected** on Dashboard and Settings.

TypeScript validation and the production build use the same command as before:

```bash
npm run build
```

No backend files, backend API contracts, or existing PR Explorer/API component files were changed for Step 7.

## OpenAI pull request analysis

Implementation and the approved live verification are complete. No paid calls were made during implementation or automated testing; live checks were performed separately with explicit approval and strict limits. Live analysis was disabled again afterward. Any further paid testing requires fresh approval. GitHub retrieval and the rest of the application continue working independently of OpenAI.

### Configuration and activation

The backend loads its ignored `.env` file at startup using python-dotenv without overriding existing process variables. Edit configuration manually in your local editor; never paste credentials into source files, frontend settings, command arguments, screenshots, or chat. The example file contains a blank key and nonsecret settings only. No edits to the real `backend/.env` were needed for this implementation.

| Backend variable | Default | Allowed limits / purpose |
| --- | --- | --- |
| `OPENAI_API_KEY` | Empty | Backend-only API credential; never exposed to React |
| `OPENAI_ANALYSIS_ENABLED` | `false` | Explicit server opt-in; leave disabled until live use is approved |
| `OPENAI_MODEL` | `gpt-6-luna` | Responses model supporting structured outputs |
| `OPENAI_TIMEOUT_SECONDS` | `30` | Overall provider-call deadline, greater than 0 and at most 60 seconds |
| `OPENAI_MAX_OUTPUT_TOKENS` | `3000` | 256–4000; includes reasoning/output tokens according to the provider |
| `OPENAI_MAX_RETRIES` | `0` | Must be zero during development; nonzero configuration is rejected |
| `OPENAI_MAX_FILES` | `10` | 1–10 analyzed files |
| `OPENAI_MAX_DIFF_CHARACTERS` | `30000` | 100–30000 diff characters total |

The default model was verified against [OpenAI's current GPT-6 Luna documentation](https://developers.openai.com/api/docs/models/gpt-6-luna), which lists Responses API and structured output support, and successfully responded in the approved live tests. It is a cost-efficient default for this bounded MVP, with low reasoning effort requested for this model. Other configured models must support the Responses API and structured outputs; their account access has not been verified. The service does not automatically substitute a different model or retry a malformed review. Model pricing and availability can change; see the official model page before approved live testing.

After explicit approval, manually set `OPENAI_ANALYSIS_ENABLED=true` in the backend environment and restart FastAPI. Leave the credential itself only in backend secret configuration. Use **one Uvicorn worker** for this local MVP: the concurrency guard and 15-second cooldown are process-local, not a distributed quota or authentication mechanism. Leave `OPENAI_MAX_RETRIES=0` for the first approved test.

### Using the feature

1. Start the backend and frontend using the existing instructions.
2. Open **New Review**, fetch a public GitHub PR, and inspect its changes.
3. After live use has been approved and enabled, select **Analyze with OpenAI**. This action may incur API charges and sends only selected public code diffs to OpenAI.
4. Read the summary, findings, scope/skipped-file information, model identifier, and token usage when available. Expand a finding for its explanation and recommended fix.

Analysis never runs on page load or automatically after fetching a PR. The backend re-fetches GitHub data server-side rather than trusting browser-supplied code, so the changes may differ from the earlier Explorer view if the PR has updated. A completed analysis disables the button for that result; refetching the PR resets the temporary analysis state. Completed results are saved to PostgreSQL. Select **Open saved review** to revisit one without running analysis again. The dashboard does not invent review statistics or findings counts.

All results are labeled **AI-generated recommendations requiring developer verification**. Empty findings mean no significant issues were identified within the selected diffs, not that the PR is defect-free. `diff_line` is a one-based position within the supplied unified patch, including hunk headers; it is not a source-file line number. The backend removes references that are not changed lines in a supplied patch and discards findings referring to files that were not sent. A valid reference is still not proof that the recommendation is correct.

### API contract

`POST /api/reviews/analyze` accepts the same validated body as PR retrieval:

```json
{"url":"https://github.com/owner/repository/pull/123"}
```

No API calls should be made to this endpoint for a live test until approval has been given and the backend gate deliberately enabled. When disabled, the endpoint returns 503 before GitHub retrieval or OpenAI client creation.

A successful response contains `repository`, `number`, `summary`, `findings`, `model`, nullable `usage`, `coverage`, and a developer-verification `disclaimer`. Each finding includes `file_path`, `severity` (Critical/High/Medium/Low), `category` (Bug/Security/Performance/Maintainability), `title`, `explanation`, `recommended_fix`, and nullable `diff_line`. Token usage includes input, output, and total tokens when supplied by the API.

Coverage reports analyzed filenames, total PR file count, skipped filenames and reasons, files not retrieved, submitted diff characters, partial status, and warnings. Errors use a sanitized `detail` object with `message` and `skipped_files`; raw provider errors, credentials, and request bodies are not returned.

| Status | Analysis error |
| --- | --- |
| 422 | Invalid PR URL or no suitable changed-code patches |
| 429 | Local analysis already running, cooldown, or provider rate limit |
| 503 | Analysis disabled, missing key, invalid configuration/credentials, or unavailable credits/quota |
| 504 | Provider deadline exceeded |
| 502 | Provider unavailable, unsupported/inaccessible model, refusal, incomplete/malformed output, or withheld credential-like output |

Existing GitHub errors retain their retrieval status codes. A refused/incomplete response is not presented as an empty successful review. Provider failures do not disable PR exploration. A timeout or browser cancellation does not guarantee that a provider request was unbilled; do not immediately repeat requests without checking their outcome.

### Input, output, and cost boundaries

- At most 10 eligible files, 10,000 characters per file, and 30,000 diff characters total. Prefixes are cut on complete lines; truncation and skipped files are reported. Serialized model input is additionally capped at 100,000 characters.
- Only supported source/configuration extensions with actual unified changed-code hunks are sent. Empty/binary/unavailable patches, unsupported/generated files, credential paths, and patches matching likely secret patterns are skipped. If none are suitable, no OpenAI request is made. Pattern matching is a conservative safeguard, not a guarantee of detecting every possible secret; inspect public PR content before sending it.
- PR descriptions, titles, author details, unrelated source files, and backend environment values are excluded from model input. Repository identity and PR number accompany selected diffs.
- All metadata and source code are treated as untrusted data in the system instructions. The model is told to ignore embedded instructions, focus on evidence-supported issues, and return an empty findings list when appropriate. No tools are enabled. Prompt injection and model mistakes cannot be completely eliminated; verify recommendations.
- Responses use `responses.parse(..., text_format=ModelReview)` with Pydantic structured output validation, at most 20 findings, and bounded text fields. `store=False` disables storing the Response for later API retrieval; it does not promise zero provider retention or override provider/account data policies.
- One in-flight local analysis across all three providers and at least 15 seconds between starts; no automatic analysis loops. SDK retries must be zero during development. Each provider has a hard overall deadline as well as an HTTP timeout.
- Only `https://api.openai.com/v1/responses` is used. Client creation overrides ambient base URLs, disables redirects and environment proxies, and suppresses SDK debug logging. Tokens stay in server-side authentication headers to their intended provider. Application code never logs credentials, source payloads, or raw provider failures.

### Offline tests

Run from `backend/` without loading the real `.env` or using actual credentials:

```bash
PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false OPENAI_API_KEY=mock-only-never-real \
  .venv/bin/python -B -m unittest discover -s tests -v
```

New tests use the official SDK with mocked HTTP transport, plus endpoint mocks. They cover valid/empty findings, schema parsing, missing usage, unreliable line references, unknown filenames, input limits and skipped files, disabled/missing-key behavior, provider errors, insufficient quota, invalid credentials, timeouts, refusal/incomplete output, retries, local overlap/cooldown, and guard cleanup. The original 23 GitHub/health tests remain unchanged. During implementation the full suite was also run with network connections blocked as an additional protection against paid requests.

Run `npm run build` from `frontend/` with the compatible Node toolchain for TypeScript and production-build verification. No frontend dependencies were added for this feature. All 47 backend tests, including the original 23, pass without paid calls.

### Approved live verification

Two separately authorized, bounded checks completed successfully using `gpt-6-luna`, at most 2 files, 5,000 diff characters, 1,500 output tokens, a 30-second timeout, and zero retries:

- A single service-level review of `psf/requests#7636` returned HTTP 200, a structured summary, and an empty findings list. It analyzed 2 files and 1,461 diff characters and reported 1,090 input plus 91 output tokens.
- A single user-triggered review through React analyzed [the synthetic evaluation PR](https://github.com/krenares/ai-pr-review-test-cases/pull/1). The user verified that the application detected the intentionally introduced division-by-zero defect.

These checks demonstrate working integration and one defect-detection case, not general accuracy or a complete security audit. The backend was restarted with live analysis disabled after testing. No secret values or credential files are included in these records.

### Analysis files

- `backend/openai_review_service.py`: opt-in configuration, input selection, concurrency guard, SDK call, and sanitized provider-error handling.
- `backend/review_schemas.py`: strict provider-output schema, typed findings, coverage, and token usage.
- `backend/main.py`: thin server-side orchestration endpoint reusing the GitHub service.
- `backend/tests/test_openai_reviews.py`: mocked provider and endpoint tests.
- `frontend/src/api/reviews.ts`: typed analysis request/response and error handling.
- `frontend/src/components/ReviewAnalysis.tsx`: provider selector, explicit action, loading/error states, summary, findings, coverage, and token display shared by all three providers.
- `frontend/src/components/PullRequestExplorer.tsx`: mounts the analysis action only after PR retrieval, preserving existing file/diff display.


## Application model selection

New Review now has dependent Provider and Review model selectors. Loading the
catalog uses metadata GETs only; it never initiates an AI review. Analysis still
requires a separate explicit button click, credentials and the existing provider
live-analysis gate. All live-analysis defaults remain false. Prices vary by model;
selection does not grant spending approval. Failures never switch providers/models
or trigger generation retries or continuation requests.

GET /api/models?provider=openai (also claude or gemini) discovers all safely
representable provider-listed IDs, then applies the documented visibility policy
in backend/model_catalog_policy.py separately from analysis eligibility.
The catalog diagnostics show each visible ID with one of four labels: Supported for code review, Requires
adapter, Incompatible, or Availability / compatibility unknown. Obsolete models and known non-review modalities are hidden; remaining disabled
options have individual restriction reasons in expandable catalog details.
Only supported options can be selected for analysis; server-side validation remains
mandatory. Catalog counts distinguish discovered IDs, hidden IDs and selectable options.

Discovery uses fixed official model-list endpoints on api.openai.com,
api.anthropic.com and generativelanguage.googleapis.com. OpenAI documents an
unpaginated /models list; no imaginary cursor API is used. Claude follows after_id /
has_more (inspecting active/deprecated/retired records before hiding obsolete entries); Gemini follows nextPageToken.
All pages are followed until exhausted, subject to explicit safety ceilings: 100
pages, 10,000 records, 1 MB per page, 10 MB total, and an 8-second overall deadline
with a 5-second per-request timeout. Zero transport retries or redirects. Identical
IDs are deduplicated; conflicting metadata fails closed for that page. Unsafe or
malformed IDs are withheld and counted. Display IDs are bounded to 512 safe
characters; execution IDs remain limited to 100 characters and exact profiles.

Successful complete catalogs are cached for 300 seconds. Missing credentials,
failures and partial catalogs use 30 seconds. Refreshing honors this server cache;
credential/configuration changes invalidate it. No provider errors, response bodies,
keys or arbitrary display metadata reach the frontend. Credentials stay in backend
headers, never URLs. A listing does not prove generation permission, quota, billing,
or successful structured output. Permission failures use sanitized messages.

`discovery_complete`, `discovered_count`, `hidden_count`, `pages_fetched`, `policy_version` and `omitted_invalid_ids`
make completeness observable. Later-page errors, cursor loops, malformed pages,
limits or deadline exhaustion preserve prior eligible visible IDs with status `partial`.
Missing models in a partial catalog have unknown availability. A complete empty list
or missing default disables the absent default, never choosing another model.
Previously confirmed default exclusions/unavailability survive transient discovery
failures and partial catalogs for that credential/configuration in the running
process; only explicit compatible metadata can clear a dynamic restriction. Static
policy exclusions always apply, including after restarts and for legacy requests.
Initial failure/missing credentials retains only the reviewed default, explicitly
access-unverified; missing credentials disables analysis in the UI. Automated tests use mocked provider listings/generation. Separately authorized
metadata-only discovery is recorded below; no generation was performed for this feature.

Technical adapter profiles (reviewed 2026-11-23; visibility policy additionally
excludes obsolete/superseded entries from new application reviews):

| Provider | Reviewed model IDs | Required existing adapter behavior |
|---|---|---|
| OpenAI (7) | gpt-6-luna, gpt-6.1-sol, gpt-6.2-sol, gpt-6.2-astra, gpt-5.2, gpt-5-mini, gpt-4.1 | Responses structured JSON, store=false; LOW reasoning only for gpt-6-luna; otherwise omit reasoning/temperature overrides |
| Anthropic (11) | claude-haiku-5-5, claude-sonnet-5, claude-opus-5, claude-opus-4-8, claude-opus-4-7, claude-opus-4-6, claude-sonnet-4-6, claude-opus-4-5, claude-opus-4-5-20251101, claude-haiku-4-5, claude-haiku-4-5-20251001 | Messages structured JSON with thinking disabled; no effort/temperature overrides |
| Gemini (11) | gemini-3.6-flash, gemini-3.8-flash, gemini-3.5-flash-lite, gemini-4-carbon, gemini-4-argon, gemini-4-neon, gemini-4-hydrogen, gemini-3.1-pro-preview, gemini-3.1-flash-lite, gemini-3-flash-preview, gemini-3-pro-preview | generateContent, response_json_schema, LOW thinking, existing combined generation cap |

These are compatibility profiles, not a claim that every account can access 29
models. Actual selectable options are the intersection with advertised compatible
metadata. Claude capability metadata, when supplied, must confirm structured output
and disabled thinking; Gemini must advertise generateContent. Output capacity must
meet the configured cap. Deprecated/retired/legacy or confirmed-shutdown models are hidden. A retirement
schedule alone does not prove retirement; ambiguous lifecycle metadata stays visible
but disabled, with an explanation. All profiles pass local mocked official-SDK serialization/parsing tests;
these cannot establish actual provider generation access or completion within a cap.

Claude Sonnet 4.5 is officially deprecated (including its alias) and is hidden
even when listing metadata omits its lifecycle.

Additional text candidates, snapshots and fine-tunes need exact reviewed profiles;
unknown naming alone never enables generation. Claude Sonnet 5.5 needs between_tools
rather than disabled thinking; Opus 5.5/Fable/Mythos require always-on/adaptive
handling. Gemini 2.5 Flash-Lite and other active unreviewed variants remain adapter-required rather than
inheriting settings from a similarly named model. Audio, image, embedding, realtime,
video and moderation APIs are not code-review adapters. Expanding discovery does
not modify benchmark-pinned services, evaluation models or evidence.

POST /api/reviews/analyze accepts an optional model along with url and provider:

    {"url":"https://github.com/owner/repo/pull/1","provider":"openai","model":"gpt-6.2-sol"}

Explicit models are validated against that provider's catalog server-side before
PR retrieval/generation. Unknown IDs and cross-provider IDs are rejected. Existing
clients omitting model retain the reviewed server default and old analysis response
shape, without introducing a metadata call. A fresh cached listing can still reject
an unavailable legacy default. Explicit selections return requested_model and model
(the actual provider-reported identifier). Known dated/version suffixes are allowed;
a different returned model family fails safely without fallback. Existing token,
diff/file, timeout, zero-retry, concurrency and cooldown controls are unchanged.

### Requested and returned model persistence

Migration 0004_review_model_selection adds only nullable
reviews.requested_model_identifier. Existing model_identifier continues to hold the
provider-reported model. Historical requested models stay null: no backfill or
historical inference is performed. History, details, AI Comparison and Combined
Quality Assessment distinguish requested from returned models; comparison still
selects the latest completed review per provider, not a new per-model experiment.

Migration 0004 was applied with explicit approval to the local development
PostgreSQL 18 database on port 5433 after identity, schema and recovery-tested
backup verification. All existing review/static records were preserved; historical
requested-model values remain null. Fresh environments must follow the same
approval and target/backup safety procedure. Review its SQL offline without credentials:

    cd backend
    .venv/bin/python -m alembic upgrade 0003_static_analysis:0004_review_model_selection --sql

Before migration, history/comparison use a SELECT-only schema-capability check and
continue reading old rows with requested identity unknown. New generation fails
its database preflight before any AI call if the new column is missing. The
migration was rendered offline and tested against a disposable SQLite database
before its approved local PostgreSQL application. No existing stored review was
rewritten, and no generation test was required.

Backend verification:

    PYTHON_DOTENV_DISABLED=1 PYTHONPATH=backend backend/.venv/bin/python -B -m unittest discover -s backend/tests -q

Frontend: use the existing local Node 22 PATH instructions above, then npm test and
npm run build (TypeScript check plus production bundle). Model-selection tests
exercise actual form state and fetch modules with mocked metadata/generation.
The evaluation directory, frozen provider services/schemas, rules and private
benchmark evidence remain unchanged. The application-only schemas/wrapper keep
benchmark behavior and executable-hash bindings isolated from this feature.

Sources: [OpenAI model listing](https://developers.openai.com/api/reference/resources/models/methods/list),
[OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs),
[Claude models/capabilities](https://platform.claude.com/docs/en/api/models/list),
[Claude thinking compatibility](https://platform.claude.com/docs/en/build-with-claude/thinking-troubleshooting),
[Gemini model metadata](https://aistudio.google.com/api-reference/models),
[Gemini structured output](https://aistudio.google.com/docs/structured-output),
[Gemini thinking levels](https://aistudio.google.com/docs/thinking).

Implementation verification: 270 backend tests passed (217 existing plus 53 new),
93 frontend tests passed (69 existing plus 24 new), and TypeScript/production build
passed. All provider metadata/generation interactions in verification were mocked.
The four existing Semgrep integration regressions use local synthetic strings, not
benchmark PRs. Automated tests use isolated databases. The local backup was separately
restoration-verified; migration 0004 was then approved and applied locally with
unchanged existing record hashes, readable history and no unexpected schema drift.

Additional compatibility references (checked 2026-11-23):

- [OpenAI GPT-4.1](https://developers.openai.com/api/docs/models/gpt-4.1), [GPT-5 mini](https://developers.openai.com/api/docs/models/gpt-5-mini), [GPT-5.2](https://developers.openai.com/api/docs/models/gpt-5.2), [GPT-6.2 Astra](https://developers.openai.com/api/docs/models/gpt-6.2-astra).
- [Claude structured output](https://platform.claude.com/docs/en/build-with-claude/structured-outputs) and [per-model thinking restrictions](https://platform.claude.com/docs/en/build-with-claude/thinking-troubleshooting), and [deprecation notices](https://platform.claude.com/docs/en/about-claude/model-deprecations).
- [Gemini model pagination](https://aistudio.google.com/api-reference/models/list-models), [structured JSON](https://aistudio.google.com/docs/structured-output), and [thinking levels](https://aistudio.google.com/docs/thinking).

Catalog visibility policy (`review-catalog-2026-11-23`):

- Provider-deprecated, retired, legacy and confirmed-shutdown records are hidden.
  Exact known aliases/snapshots are grouped with a reason and official source URL
  in `model_catalog_policy.py`; new entries require documented review.
- No numeric version cutoff, model-ID prefix, release-age calculation, or assumption
  that every older model is obsolete. Active economical GPT-5 mini, Claude 4.x
  entries and Gemini 2.5 Flash-Lite are not hidden solely because newer models exist.
- Two explicit application-curation exclusions are distinct from provider retirement:
  GPT-5.2 (the provider recommends its latest flagship) and Gemini 3 Flash Preview
  (the provider names stable Gemini 3.6 Flash as its replacement).
- Known audio/image/video/embedding/realtime/moderation outputs and incompatible
  advertised generation methods are hidden. Text models accepting image input
  remain eligible. Unrecognized IDs are disabled pending review, not called obsolete.
- At most three executable recommendations per provider appear first, followed by
  other supported models and a separate disabled/unverified group. Recommendations
  are app workflow choices, not evidence of accuracy or guaranteed cost/access.
- Existing configured defaults are never replaced automatically. Excluded defaults
  produce a configuration error or no selectable default. Policy exclusions are
  checked server-side even for manually crafted/legacy requests, without changing
  historical requested/returned identities, evaluator models or benchmark evidence.

Official lifecycle references checked 2026-11-23:
[OpenAI API deprecations](https://developers.openai.com/api/docs/deprecations),
[Claude lifecycle](https://platform.claude.com/docs/en/about-claude/model-deprecations),
[Gemini lifecycle](https://aistudio.google.com/docs/deprecations), and
[Gemini 1.5 shutdown notice](https://aistudio.google.com/docs/changelog#09-29-2025).
Visibility is limited by listing permissions and metadata completeness. New unknown
aliases require review; they are never silently mapped to another model. Listings
and policy checks do not establish successful generation access or quota readiness.

Anthropic model-listing contract correction (2026-11-23):

The previous HTTPX listing serialized the lifecycle array as repeated bare
`lifecycle=...` parameters, which Anthropic rejected with HTTP 400. The installed
official Anthropic Python SDK 2.8.0 serializes arrays using bracketed names:
`lifecycle[]=active&lifecycle[]=deprecated&lifecycle[]=retired`. Discovery now uses
that wire format on every page, retaining `limit=100`, `after_id`, Bearer auth and
`anthropic-version: 2026-10-21`. No API-version downgrade, automatic retry, or
fallback generation was introduced. Mocked tests compare serialization and headers
with the installed official SDK and verify later-page errors remain explicitly partial.

Authorized metadata-only verification returned HTTP 200 in one complete page:
14 discovered, 14 visible, 9 selectable, 5 disabled, zero hidden/invalid IDs.
These are account-scoped observations, not a guarantee of generation access or quota.
All current returned models remain visible. The disabled Fable 5/5.1/5.2 and Opus 5.5
models need always-on/adaptive reasoning handling; Sonnet 5.5 needs `between_tools`.
They are not made executable by changing only a model ID or advertised metadata:
the existing frozen Messages adapter sends `thinking: disabled`. No reasoning adapter
or benchmark configuration changed, and no provider generation request was made.

References: [Anthropic Models API](https://platform.claude.com/docs/en/api/models/list),
[API versioning](https://platform.claude.com/docs/en/api/versioning), and
[thinking-mode restrictions](https://platform.claude.com/docs/en/build-with-claude/thinking-troubleshooting).

Review dropdowns show only backend-selectable models with listed availability and
supported review compatibility. Unverified fallback IDs and disabled/unavailable
options remain in collapsed catalog diagnostics, not the dropdown. Recommended
models come first, followed by other eligible options. A provider with no eligible
models shows a clear message and disables analysis. Switching providers selects the
eligible configured default, or the first eligible option, without initiating analysis;
the exact displayed model is still sent explicitly on a manual click.
AI Comparison is a read-only saved-review report with no model dropdown. History,
saved details and comparison continue showing recorded model identities even when
they are no longer selectable. Backend discovery, policy and validation are unchanged.

### Saved-review dashboard

The Dashboard reads `GET /api/dashboard` to display PostgreSQL-backed AI review
and finding totals, review counts for OpenAI, Anthropic (including historical
Claude records), and Gemini, and the five newest saved reviews. Each saved
provider/model run counts once, including zero-finding reviews and any saved
non-completed statuses; these totals are not unique PR counts. Findings are
counted independently to avoid inflating review totals. Recent entries link to
saved details and retain recorded requested/returned model identifiers.

Dashboard totals exclude static-analysis findings and private benchmark results.
“Providers represented” describes saved records, not live API availability.
Loading, database errors, and an empty database have separate states; a failed
request never displays invented zero totals. Refresh reloads saved data only and
never starts AI analysis or a scan. Use Review History for paginated older records.
The existing backend connection indicator checks API health separately from the
dashboard's database request. Settings describes integrations without claiming
that provider access, quota, or live analysis is enabled.

### Local AI analysis readiness

`GET /api/analysis-readiness` is a read-only, uncached snapshot of each provider's
local enabled state, credential presence (boolean only), validated configuration,
and the existing shared concurrency/cooldown guard. It does not discover models,
contact providers, access PostgreSQL, acquire request slots, or change settings.
`can_initiate` means local configuration and guard prerequisites pass at the time
of the snapshot; it is not execution authorization or verified generation access.
Authentication, billing, quota, selected-model access, PR eligibility and review
storage are not verified by this endpoint. No secret values or configuration
validation diagnostics are returned.

New Review checks readiness independently from model discovery. Analyze requires
both a selectable model and locally ready provider. Disabled, missing-credential,
invalid-configuration, busy, cooldown, loading and unknown/error states block the
action with an explanation. Use **Refresh readiness** after an operator changes
server configuration or a cooldown expires. Provider switching refreshes readiness,
and a submitted review refreshes it afterward without automatically retrying the
analysis. Existing execution-time server validation remains authoritative; readiness
can become stale and never bypasses model validation, storage checks or cost limits.

### Descriptive change metrics and review-priority context

The Explorer opts into `POST /api/pull-requests/fetch?include_metrics=true`, which
adds `change_metrics`. The default request preserves the original response shape.
The opt-in fields use GitHub's
validated `changed_files`, `additions`, `deletions`, and `changed_lines = additions
+ deletions`. The Explorer calls this **Changed lines (added + removed)**. This is
line churn, not unique source lines, total LOC, complexity, or defect probability.
Required missing GitHub totals fail existing upstream validation rather than become
zero. Totals come from PR metadata even when patches are omitted or truncated;
`patch_coverage` describes retrieved patch completeness separately. This contract
does not capture a revision, so these live retrieval totals are not silently joined
to historical review snapshots.

Combined Assessment adds optional `quality_metrics` to its existing saved-only
response. A selected static snapshot can supply its stored changed-file total and
head revision. Historical additions, deletions and churn are not stored and remain
null; AI files-analyzed counts are never substituted for total PR files. Opening
the report performs no GitHub retrieval or new analysis.

The versioned **reported-severity-v1** heuristic assigns review priority from the
highest reported severity among available AI findings and normalized Semgrep head
findings. It excludes baseline findings. Identical or overlapping reports do not
increase priority; report counts remain per source, without deduplication or a
combined unique-defect total. Critical/High/Medium/Low are the analyzers' reported
labels, not independently validated risk. With no positive findings, missing or
incomplete/unknown current-source coverage yields `unknown`; all available planned
sources with reported scope and no findings yield `no_reported_findings`, never
“safe.” Unclassified normalized severity also yields unknown. Positive reported
severity can coexist with missing sources or limited coverage, shown prominently.
Historical AI revision alignment remains unknown in every case.

Expandable breakdowns keep each AI provider, Semgrep head and Semgrep baseline
separate. AI categories use the existing four-category schema. Semgrep categories
are not persisted and remain null rather than inferred from a rule name; original
scanner severity and rule metadata remain in the existing detailed findings.
Missing findings counts are null, completed zero findings are zero, and coverage
limitations remain explicit. Live and saved AI review pages reuse a compact finding
breakdown, counting reports including duplicates. There is no calibrated security
score, predicted defect likelihood, agreement metric or measured accuracy claim.
Existing comparison/history responses, model selection and execution safeguards
remain intact. No schema migration or historical-record backfill is required.

### GitHub PR comment preparation (preview/copy by default)

Open a saved AI review and choose **Prepare GitHub Comments**, or use that link on
an AI provider card in Combined Assessment. On the comment page, explicitly load
the saved findings and current public PR, then edit, select, copy or discard
suggestions. Preparing and previewing only read GitHub; they never run AI, run a
scanner, or write review records. Up to five selected comments can be previewed at
once. Comment text is displayed literally, not rendered as executable HTML.

Historical AI reviews do not store their analyzed commit or original patch. Thus
all suggestions initially remain **general PR comments**, even when a historical
source line was saved. No historical line is automatically promoted to an inline
target. To make an inline suggestion, inspect a verified current changed line and
explicitly confirm that the finding still applies. The preview shows the target
repository, PR, current head SHA, path, line and side. Missing, truncated, malformed
or unsafe line data stays general. Verified renames can supply current targets;
removed lines use `LEFT`, added lines use `RIGHT`. Current GitHub review comments
use `commit_id`, `line`, and `side`, not the deprecated `position` parameter.
See [GitHub's review-comment contract](https://docs.github.com/en/rest/pulls/comments#create-a-review-comment-for-a-pull-request)
and [general PR comments](https://docs.github.com/en/rest/issues/comments#create-an-issue-comment).

The new endpoints are scoped to an existing saved review UUID:

- `POST /api/reviews/{review_id}/github-comments/prepare`: read-only preparation;
  returns an expiring draft, editable findings and verified current line choices.
- `POST /api/reviews/{review_id}/github-comments/preview`: read-only revalidation;
  accepts a draft ID and 1–5 selected finding IDs, edited bodies, optional location
  IDs and explicit location confirmations. Returns exact bodies and a short-lived
  publication challenge. Editing/discarding invalidates the frontend preview.
- `POST /api/reviews/{review_id}/github-comments/publish`: **disabled by default**;
  requires the exact preview, confirmation phrase, acknowledgement, capability
  header and trusted local frontend origin. It posts individual comments only;
  it never submits a review, approves a PR, or merges code.

Drafts expire after 15 minutes; previews after five. They are held only in memory,
so a backend restart invalidates them. Inputs are bounded to 20 findings, 6,000
characters per editable body and 128 KB per request. Current diff retrieval uses
existing GitHub limits (200 files, 20,000 patch characters per file, 200,000 total)
and offers at most 1,000 changed-line choices. Unsafe source literals are withheld.
The server never accepts arbitrary repository, SHA, path or line values from the
publish request. It validates the current public target and both PR revisions,
permissions, complete bounded duplicate-comment listings and exact locations again
before publication. General comments include the inspected commit as context.

Optional publication requires a **separate future configuration and explicit user
confirmation**. Keep these defaults in `backend/.env.example` unchanged unless
publication is intentionally authorized:

```
GITHUB_COMMENT_PUBLICATION_ENABLED=false
GITHUB_COMMENT_TOKEN=
GITHUB_COMMENT_TOKEN_WRITE_CONFIRMED=false
GITHUB_COMMENT_REPOSITORIES=
```

Use a dedicated repository-scoped fine-grained token or supported GitHub App token
with **Pull requests: write**; do not broaden the normal `GITHUB_TOKEN` or expose any
token to React. The configured repository must be explicitly allowlisted. The
operator must verify the token's write permission in GitHub's settings; token
listing/read access does not prove that permission. This implementation also
conservatively requires a verifiable repository write/maintain/admin role. An
unverifiable role or inaccessible token fails closed. Preview/copy needs no write
token and remains available while publication is disabled.

Before any write, an owner-only, create-only claim is fsynced under the Git-ignored
`backend/.local/github-comment-publications/`. A shared nonblocking lock serializes
participating workers. Each saved finding is consumed across previews and restarts,
including uncertain deliveries and unattempted selections in a halted batch; there
are no automatic retries, refunds, recovery or replay endpoints. Tracking markers
and exact-body checks detect app duplicates, not semantic equivalence of findings.
Interrupted/invalid ledger files stop publication and require manual inspection.
Claims contain hashes/identifiers, not credentials or raw comment bodies.

GitHub has no atomic expected-head condition for general comment creation. Another
actor may change the PR or post a comment between the last check and a write. The
application checks again after acknowledgement and halts without retry if data
becomes stale; it cannot retract or guarantee an atomic multi-comment operation.
Inspect GitHub manually after any uncertain outcome. These are local-development
controls, not multi-user authentication: keep FastAPI on loopback. Public hosting
would require an authenticated authorization layer before enabling publication.
No live comment publication was performed during implementation.

### Workspace appearance and review-status labels

The PR Review Assistant interface shares a responsive navigation shell, semantic
color tokens, expandable finding cards and a System/Light/Dark appearance selector.
The appearance preference is stored locally in the browser; it changes no server
configuration. Operational connection diagnostics live under Settings.

Review-status labels summarize the available evidence, not a risk score or merge
approval. Complete, known-scope analysis with zero findings uses **No issues found**
(green). High/Critical reports use **Action needed** (red), Medium uses **Review
advised** (orange), and Low uses **Minor findings** (muted blue). Partial, missing,
uncompleted or uncertain coverage takes precedence and remains **Incomplete /
Unknown** (neutral); the original severity badges and report counts remain visible.
A live AI result must have nonempty, fully analyzed input with no skips, omitted
files or warnings to qualify as known-complete. Static head and baseline summaries
are separate and require completed scans, recorded file coverage and no reported
limitations. Historical AI records cannot prove full PR coverage, so zero saved
findings do not receive a green summary. Combined evidence stays neutral because
historical AI revisions cannot be aligned with the static snapshot. Counts include
duplicate reports and are never combined into a unique-defect or accuracy score.
Stored findings, severity classifications and evaluation methods are unchanged.

### Individual developer permissions and usage reservations

Administrators can load and save each member's permissions from the account list
in Admin Dashboard/Users. PR fetching, static scans and AI reviews default to
disabled; absent policies also deny access. Monthly review/spend allowances and
input/output caps default to zero, with no providers allowed. Members see only
their own allowance and private results. GitHub comment preparation/publication
remains admin-only. Admin execution retains its existing global safeguards and is
not charged to developer allowances.

`GET /api/account/allowance` returns the signed-in user's UTC calendar-month
allowance; admin-only GET/POST `/api/admin/allowances/{user_id}` manages policies.
Session, CSRF, active-account checks and global provider flags remain mandatory.
New Review and Static Analysis are permission-gated; the backend is authoritative.

Developer AI calls require a unique `X-Review-Request-ID`, an approved compatible
model and fresh model-specific pricing. The version-2 catalog in
[backend/pricing/models.json](backend/pricing/models.json) covers every currently
approved active adapter ID; missing, expired, malformed or unsupported billing
metadata blocks generation, including admin generation. Verification is valid
for at most 24 hours and does not verify provider account access or guarantee
an invoice ceiling. See [pricing and maintenance instructions](backend/pricing/README.md)
for exact USD rates, official sources, cache-write/read billing, context tiers,
announced changes, standard-tier enforcement and operator refresh procedures.
An optional complete `DEVELOPER_REVIEW_PRICING_JSON` document overrides the bundled
catalog; legacy metadata fails closed. Authenticated `GET /api/pricing` reports
sanitized metadata without provider calls.

Before dispatch a transaction locks the account row, rechecks permissions and
monthly counts/holds, and commits a permanent reservation with request/payload
hashes, model, token bounds, rates and USD hold. Input is conservatively bounded
by twice serialized UTF-8 prompt/schema bytes plus 4,096 overhead tokens; input
above the user's cap is rejected. Output is capped at the smaller server/user
limit. Holds use the maximum applicable input/cache-write rate and combined output
rates, rounded upward. Missing cache partitions receive no invented discount.
Reservations begin `uncertain`, so failures, cancellations and crashes never
refund/recycle allowance. Successful persistence and verified usage mark completion.
Unknown/over-limit usage is rejected before review persistence. A consumed request
key cannot be replayed, even in a new month. There is no automatic retry or reset
endpoint; policy changes do not rewrite historical holds.

Migration `0007_developer_quotas` only adds `developer_policies` and
`usage_reservations`; it neither changes accounts/ownership nor backfills reviews.
The local database is at revision 0007 after the separately authorized,
backup-verified cutover. This pricing feature changes no schema, allowance,
previous reservation or saved review. New completions store conservative usage
estimates in existing accounting JSON fields; failed or uncertain attempts retain
all holds. Automatic downgrade refuses to erase accounting evidence. Fresh price
verification, explicit administrator-assigned permissions/allowances and separate
operator approval are still required before deliberately enabling globally
disabled providers.
