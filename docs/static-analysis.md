# Static-analysis foundation — Step 13.1

This document describes the initial non-persisting Step 13.1 foundation. [Step 13.2 adds separate static PostgreSQL storage and history](static-persistence.md), with its migration applied locally after explicit approval, and supersedes the original POST storage behavior. Step 13.3 adds the explicit scan form and results display at `/static-analysis`. Static analysis remains independent of AI reviews and runs only on an explicit POST. **No live GitHub scan was performed during implementation. Obtain approval before a live verification scan.**

## Local installation

Semgrep Community Edition is pinned to **1.185.0** in `backend/requirements-static.txt`. Its dependency graph is deliberately isolated from the application SDKs. On this Mac the installed wheel is the macOS ARM64 build, running in a project-local Python 3.13 virtual environment. Use a compatible Python (the published wheel supports Python 3.10–3.14); do not replace the application's existing environment.

From the project root:

```bash
backend/.venv/bin/python -m venv backend/.tools/semgrep
backend/.tools/semgrep/bin/python -m pip install -r backend/requirements-static.txt
```

The application still runs with `backend/.venv`. No Semgrep dependencies were added to `backend/requirements.txt`. `.tools/` is already Git-ignored. The adapter uses a fixed tool path, rejects incompatible output versions, and never searches the user's PATH for another scanner. Transitive dependencies are not fully locked in this first step; record a full tool lock before a reproducible evaluation environment is frozen.

## Manual API

`POST /api/static-analyses` accepts the same validated public GitHub URL shape as the existing PR explorer:

```json
{"url":"https://github.com/owner/repository/pull/1"}
```

This request contacts GitHub and scans bounded complete source files locally. Do not run it against GitHub without approval. Restart FastAPI after installing updated code; preserve `OPENAI_ANALYSIS_ENABLED=false`, `ANTHROPIC_ANALYSIS_ENABLED=false`, and `GEMINI_ANALYSIS_ENABLED=false`. The local backend was restarted after the approved Step 13.2 migration.

The typed response includes canonical base repository/PR, head repository, head/base/merge-base SHAs, engine and rule-set version/hash, run status, per-file/per-side coverage, head findings, separate baseline findings, warnings, and a verification disclaimer. Each finding has a rule ID, application severity, trusted fixed message, file range, revision SHA, coverage status, and `attribution: "not_assessed"`. No source text, matched literals, scanner stderr, credential, or raw upstream diagnostic is returned. Baseline findings are not automatically labeled new, pre-existing, or resolved.

Statuses: `completed` means eligible retrieved head inputs were scanned without reported gaps; it does not mean defect-free. `partial` means at least one head file was analyzed with known gaps elsewhere. `unavailable` means no head file has confirmed complete analysis. Per-file statuses distinguish analyzed, skipped, expected absence, and analyzer errors. Empty results alongside parser failures are never presented as a clean analysis. File totals are from GitHub; baseline/head coverage rows are not interchangeable with the number of unique PR files.

Validation returns 422. Missing public sources return 404; moving PR snapshots and duplicate file lists return 409; rate limits and concurrent scans return 429; upstream/invalid scanner output returns 502; unavailable local tools return 503; deadlines return 504. Best-effort per-file/baseline failures appear in coverage instead of discarding usable head results. There are no retries.

## Retrieval and trust boundary

`StaticSourceService` reuses existing URL validation, GitHub timeout/token settings, credential-content exclusions, and the 200-file/100-per-page listing cap. It deliberately does not use truncated patches as source or change the existing `GitHubService.fetch()` contract.

1. Validate public base/head repository identities and immutable 40-hex SHAs. Fetch head blobs from the validated fork repository, not the base by assumption.
2. Read the bounded PR file listing, retaining rename paths and statuses. Recheck head/base SHAs and file count before retrieving source; reject a PR that moved.
3. Resolve immutable commit trees, walk nonrecursive directory trees, and accept only regular Git blob modes. Reject symlinks, submodules, traversal, hidden/configuration paths, non-ASCII paths, case-colliding head paths, generated directories, unsupported extensions, and excessive nesting.
4. Check file sizes before retrieval; decode UTF-8 only, reject NUL/binary/LFS pointers and credential-like content, and verify Git blob SHA-1 plus exact declared length. Record a SHA-256 content hash for coverage.
5. Retrieve head inputs first. Best effort: request the merge-base between pinned target/head SHAs and retrieve corresponding baseline files. Renames use the previous path; removals have expected head absence and can have baseline content; additions/copies have no corresponding baseline file. A copy's origin is not inferred.

All requests use reconstructed paths at `https://api.github.com`, no redirects or ambient proxy configuration, no arbitrary download URLs, and a bounded streamed JSON response reader. Optional GitHub authentication is used only by the parent HTTP client; it is never sent to the scanner.

Limits: 200 listed files, 20 selected source paths, 250,000 bytes per source file, 5,000,000 source bytes combined across head and baseline, 120 HTTP requests, 2,000,000 decoded response bytes per HTTP request, 20,000,000 cumulative HTTP bytes, 10 path components, and a 45-second total retrieval deadline. Metadata directory listings or merge-base responses can hit the same limits and become unavailable. Deleted files count toward the selected-path budget. Baseline is subordinate to the head budget.

## Analyzer execution

`StaticAnalyzer` is an async protocol with engine/rule version information and normalized results. `SemgrepAnalyzer` is the first implementation. `StaticAnalysisService` owns an independent process-local guard covering retrieval and both scans. Use one FastAPI worker; this guard is not a distributed quota.

Only source files and a copy of the application-owned `static_rules/rules.json` are written under a private temporary workspace in `backend/.tools/static-workspaces`. No archive extraction, Git checkout, package installation, build, repository script, project configuration, plugin, or repository program is executed. The scanner is run without a shell. Native Semgrep rules parse source; they do not run it. The installed Semgrep entrypoint is used because `python -m semgrep` is rejected by this release.

Flags force the CE/OSS engine, local rules, one worker, 512 MB engine memory budget, 3-second per-rule/file timeout, 250 KB target limit, no repository ignore configuration, and no suppression by repository `nosem` comments. Telemetry, version checks, and OpenTelemetry SDK activity are disabled. No login, cloud service, remote rule download, secrets-validation, or supply-chain scan is enabled. JavaScript rules are explicitly restricted to JS/JSX paths to avoid double reporting on TypeScript.

The child environment is an allowlist: a fixed system PATH, workspace-local HOME/config/cache/temp/settings paths, locale and disabling flags. It inherits no API keys, database URL, tokens, proxy variables, or PYTHONPATH. Each scanner subprocess has a 30-second wall-clock deadline, CPU/file-size/file-descriptor limits, and a 2 MB limit on each stdout/stderr stream. Timeout, oversized output, cancellation, failure, and normal completion all terminate the process group and clean the disposable workspace. The whole request has a 110-second deadline. No source or raw diagnostics are logged. At most 200 findings per revision are returned, with explicit truncation warnings.

These controls are **not an OS security sandbox or enforced network isolation**. They disable optional scanner network behavior and avoid executing repository code. For this local MVP use curated, public test cases. Arbitrary hostile code can still exercise parser vulnerabilities; stronger OS isolation is future work. Rule-based checks do not establish whole-program safety. Native engine memory limits are not a hard aggregate memory quota for the Python wrapper and all descendants.

## Project-owned rules and verified scope

Rule bundle `capstone-static-v1` has ten project-authored rules; no third-party rules were downloaded. The engine is LGPL 2.1; keep engine and rule licensing distinct. Messages and normalized severities come from the trusted local catalog, not scanner-interpolated source text.

| Language | Positive rules exercised | Syntax exercised |
|---|---|---|
| Python | dynamic `eval`, literal division by zero | Function definitions, calls and numeric expressions |
| JavaScript | dynamic `eval`, literal division by zero | Functions and `const` declarations |
| TypeScript | dynamic `eval`, literal division by zero | Typed function parameters/returns and numeric declarations |
| Java | explicitly qualified MD5 factory, literal division by zero | Classes, methods, throws and calls |
| C# | explicitly qualified MD5 provider construction, literal division by zero | Classes, methods, construction and expressions |

Actual CE execution passed for all ten rules across those five languages. Clean Python, TypeScript, and C# controls produced no findings. Incomplete Python source produced parser/rule errors and incomplete coverage. An additional C# `public record Person(string Name);` probe parsed without errors in this pinned binary. That single probe is **not** a promise of full modern C# support: Semgrep's CE documentation lists C# support through 7.0, and support varies by syntax and rule. JSX/TSX extensions are accepted but their framework-specific syntax has not been separately verified. Full language-version compliance is not claimed.

The initial rules are intentionally narrow. MD5 and `eval` matches require contextual verification; neither is automatically exploitable. Literal-zero division differs between integer and floating-point semantics, so messages reflect that. These rules do not infer arbitrary zero-count regressions, business invariants, missing validation, broad maintainability smells, cross-file dataflow, dependencies, or framework-specific security properties. Do not advertise the previously AI-detected synthetic regression as necessarily detected by this rule set.

## Tests

From `backend/`, with the scanner environment installed:

```bash
PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false ANTHROPIC_ANALYSIS_ENABLED=false GEMINI_ANALYSIS_ENABLED=false .venv/bin/python -B -m unittest discover -s tests -v
```

GitHub responses are mocked. Real scanner integration tests run only synthetic strings inside project-local disposable workspaces. Tests check immutable fork retrieval, rename/deletion/addition semantics, pagination, symlink/submodule rejection, unsafe paths, budgets, hash verification, binary/LFS/credential exclusions, metadata races, rate limits and other failures, baseline gaps, secret-free child environments, runner output limits, timeout/cancellation cleanup, normalization, partial coverage, concurrency, endpoint behavior, and actual five-language rule execution. Missing pinned Semgrep is an actionable test failure rather than a silently skipped language check.

Implementation verification: **185 backend tests passed** (all previous 150 plus 35 new). The full suite ran with dotenv disabled, all AI gates false, and Python socket connections blocked. Actual Semgrep tests used only local synthetic source. No live GitHub scans, AI calls, database changes, or frontend changes were performed. No temporary scan directories remained afterward.

Separately approved live verification of `krenares/ai-pr-review-test-cases` PR #1 completed with HTTP 200 in 6.405 seconds using Semgrep CE 1.185.0 and the ten local rules. Complete `calculator.py` source was analyzed at both head and merge-base revisions; no files were skipped or omitted, and both revisions had zero findings. This was the pre-persistence Step 13.1 endpoint, so no static run was saved. The narrow literal-zero rule does not infer the missing count-validation defect. Temporary workspaces were cleaned; no retry, fallback, or AI request occurred. Future live scans require separate approval.

Official references: [Semgrep 1.185.0 package](https://pypi.org/project/semgrep/1.185.0/), [CE language matrix](https://docs.semgrep.dev/semgrep-ce-languages), [CLI controls](https://docs.semgrep.dev/cli-reference), [GitHub trees](https://docs.github.com/en/rest/git/trees), [GitHub blobs](https://docs.github.com/en/rest/git/blobs).
