# AI-Powered Pull Request Review & Software Quality Assistant

A master's capstone project exploring how AI-assisted pull request reviews and static analysis can help developers improve code quality. The planned assistant will retrieve pull request information from GitHub, analyze proposed code changes, and present actionable review feedback through a web interface.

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
backend/   FastAPI endpoints, typed schemas, GitHub service, and tests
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

The FastAPI backend provides health checks, public GitHub PR retrieval, and an opt-in `POST /api/reviews/analyze` endpoint using the OpenAI Responses API. OpenAI analysis is disabled by default. Mocked tests and explicitly approved, bounded live tests have passed, including a manual React review that detected an intentionally introduced defect in a synthetic public PR. New Review retains the working Pull Request Explorer and adds an explicit analysis action after retrieval. Dashboard, History, Comparison, and Settings remain available. Claude, Gemini, PostgreSQL, authentication, and static analysis are not integrated.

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

`requirements.txt` lists FastAPI, Uvicorn, HTTPX (GitHub requests), python-dotenv (backend configuration), and the official OpenAI Python SDK. Their required supporting packages are installed automatically. The `.venv/` directory is excluded from Git. No separate test framework is required; backend tests use Python's built-in `unittest`.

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

## Dashboard navigation (Step 7)

| Route | Page | Current functionality |
| --- | --- | --- |
| `/dashboard` | Dashboard | Welcome, real capability availability, backend status, and an action to start a new review |
| `/reviews/new` | New Review | Existing public GitHub PR retrieval, metadata, file lists, diffs, and incomplete-data warnings |
| `/reviews/history` | Review History | Empty state explaining that persistence is not implemented |
| `/comparison` | AI Comparison | Planned OpenAI, Claude, and Gemini comparisons; no provider connections or result data |
| `/settings` | Settings | Application information, backend status, and the configured API base URL |

`/` redirects to `/dashboard` without adding an extra browser history entry. Unrecognized routes display a Page not found state with a dashboard link. React Router's `BrowserRouter`, `Routes`, nested `Outlet`, `Link`, and `NavLink` provide client-side navigation and active-link highlighting. Browser back/forward navigation is supported; page titles and heading focus update on route changes.

The desktop sidebar can collapse to labeled icon links (accessible names remain available). Below 900px, a menu button reveals an in-flow navigation menu, which closes after a route change. Narrow screens stack dashboard cards and PR form controls vertically. No UI framework or icon package was added.

The **Total Reviews**, **Findings Detected**, and **AI Models Available** cards intentionally show **Not available yet**. There are no mock counts, findings, completed reviews, or AI outputs. The New Review page reuses the existing `PullRequestExplorer` component without changing its request or rendering behavior. PR form/results are temporary page state and reset when leaving the route or refreshing; no history, database, or browser persistence is implemented.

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
    ComparisonPage.tsx
    SettingsPage.tsx
  components/
    BackendStatus.tsx           Existing health connection indicator
    PullRequestExplorer.tsx     Existing PR Explorer, unchanged in Step 7
    EmptyState.tsx
    Icon.tsx
  api/
    config.ts                   Shared base URL
    health.ts                   Existing health request
    pullRequests.ts             Existing GitHub PR request and response types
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
| `OPENAI_MAX_RETRIES` | `0` | 0–1 SDK retries; zero avoids automatic duplicate spending |
| `OPENAI_MAX_FILES` | `10` | 1–10 analyzed files |
| `OPENAI_MAX_DIFF_CHARACTERS` | `30000` | 100–30000 diff characters total |

The default model was verified against [OpenAI's current GPT-6 Luna documentation](https://developers.openai.com/api/docs/models/gpt-6-luna), which lists Responses API and structured output support, and successfully responded in the approved live tests. It is a cost-efficient default for this bounded MVP, with low reasoning effort requested for this model. Other configured models must support the Responses API and structured outputs; their account access has not been verified. The service does not automatically substitute a different model or retry a malformed review. Model pricing and availability can change; see the official model page before approved live testing.

After explicit approval, manually set `OPENAI_ANALYSIS_ENABLED=true` in the backend environment and restart FastAPI. Leave the credential itself only in backend secret configuration. Use **one Uvicorn worker** for this local MVP: the concurrency guard and 15-second cooldown are process-local, not a distributed quota or authentication mechanism. Leave `OPENAI_MAX_RETRIES=0` for the first approved test.

### Using the feature

1. Start the backend and frontend using the existing instructions.
2. Open **New Review**, fetch a public GitHub PR, and inspect its changes.
3. After live use has been approved and enabled, select **Analyze with OpenAI**. This action may incur API charges and sends only selected public code diffs to OpenAI.
4. Read the summary, findings, scope/skipped-file information, model identifier, and token usage when available. Expand a finding for its explanation and recommended fix.

Analysis never runs on page load or automatically after fetching a PR. The backend re-fetches GitHub data server-side rather than trusting browser-supplied code, so the changes may differ from the earlier Explorer view if the PR has updated. A completed analysis disables the button for that result; refetching the PR resets the temporary analysis state. Results are not saved, and the dashboard does not invent review statistics or findings counts.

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
- One in-flight local analysis and at least 15 seconds between starts; no automatic analysis loops. SDK retries default to zero and cannot exceed one. A hard overall provider deadline also bounds retries.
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
- `frontend/src/components/OpenAIAnalysis.tsx`: explicit action, loading/error states, summary, findings, coverage, and token display.
- `frontend/src/components/PullRequestExplorer.tsx`: mounts the analysis action only after PR retrieval, preserving existing file/diff display.
