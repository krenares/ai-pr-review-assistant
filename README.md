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
backend/   Minimal FastAPI application and Python dependencies
frontend/  React + TypeScript homepage, powered by Vite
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

The initial FastAPI backend provides `GET /health`, returning `{"status": "ok"}`. The React homepage now checks this endpoint on page load and displays its connection status. Database connections and external integrations are planned for later steps.

## Start the backend on macOS

Prerequisite: Python 3.10 or newer available as `python3` (initially verified with Python 3.13.2).

In Terminal, navigate to the project and activate the backend virtual environment:

```bash
cd "/Users/krenki/Desktop/Capstone Project/backend"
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

`requirements.txt` lists FastAPI (the web framework) and Uvicorn (the server that runs the application). Their required supporting packages are installed automatically. The `.venv/` directory is excluded from Git.

## Start the frontend on macOS

Use Node.js 22.12 or newer in the Node.js 22 release line, or Node.js 24 or newer, with npm. The default Node.js on this machine was too old, so this working copy includes an ignored, project-local Node.js 22 and npm toolchain under `frontend/.tools/`. No system Node.js installation was changed.

In a new Terminal window:

```bash
cd "/Users/krenki/Desktop/Capstone Project/frontend"
export PATH="$PWD/.tools/node_modules/node/bin:$PWD/.tools/node_modules/.bin:$PATH"
node --version
npm --version
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open <http://127.0.0.1:5173> in your browser. Press `Control+C` to stop the frontend. Run the backend in a separate Terminal window using the instructions above to see **Backend Connected**. The homepage remains usable when the backend is unavailable.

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
cd "/Users/krenki/Desktop/Capstone Project/backend"
source .venv/bin/activate
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 — frontend:**

```bash
cd "/Users/krenki/Desktop/Capstone Project/frontend"
export PATH="$PWD/.tools/node_modules/node/bin:$PWD/.tools/node_modules/.bin:$PATH"
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open <http://127.0.0.1:5173>. The indicator initially displays **Checking backend connection…**, then **Backend Connected** after a successful health response. FastAPI allows browser requests from `http://127.0.0.1:5173` and `http://localhost:5173` using its built-in CORS middleware.

The browser's Fetch API sends `GET /health`. A successful HTTP response with a JSON object containing `"status": "ok"` is required. Network errors, HTTP errors, invalid/unexpected JSON, and requests taking longer than five seconds display **Backend Unavailable**. This is a page-load check, not continuous monitoring: reload the page after stopping or restarting the backend to check again.

To verify the failure state manually, stop the backend with `Control+C` in Terminal 1, then reload the homepage. Restart the backend with the same command and reload again to confirm recovery. Stop each application with `Control+C` in its own terminal when finished.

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
- `src/App.tsx`: contains the homepage and its planned-capability content.
- `src/components/BackendStatus.tsx`: manages loading, connected, and unavailable states with request cleanup and a timeout.
- `src/api/health.ts`: reads the backend base URL, fetches `/health`, and validates the response.
- `src/vite-env.d.ts`: types the optional `VITE_API_BASE_URL` variable.
- `.env.example`: documents the local backend URL.
- `src/index.css`: provides the responsive layout, typography, and colors using plain CSS.
- `index.html`: defines the browser title, description, and React mounting element.
- `vite.config.ts`: enables React support in Vite.
- `tsconfig.json`: enables strict TypeScript checking.
- `package.json`: defines dependencies and development/build/preview commands.
- `package-lock.json`: records the dependency versions installed by npm.

Runtime dependencies are `react` and `react-dom`. Development dependencies are `vite`, `@vitejs/plugin-react`, `typescript`, `@types/react`, and `@types/react-dom`. No UI component library is used.
