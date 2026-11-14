# Static-analysis persistence — Step 13.2

**Migration `0003_static_analysis` was applied with explicit approval to the capstone PostgreSQL 18 database on port 5433**, after a custom-format backup was restored and verified in an isolated PostgreSQL 18 instance. The existing three AI reviews, two findings, and four reviewed-file records retained their full-row fingerprints and constraints. Synthetic static save/read and zero-findings checks passed inside a rolled-back transaction; all three static tables remained empty. FastAPI was restarted with all AI providers disabled; health and static history returned HTTP 200. New installations still require explicit migration approval and target verification before upgrading.

## Separate schema

Three new tables share the existing SQLAlchemy `Base` and PostgreSQL configuration, but have no relationships to AI reviews:

- `static_analysis_runs`: UUID primary key; canonical PR URL; repository owner/name and PR number; head repository, head SHA, target SHA, nullable merge-base SHA and baseline availability; analyzer name/version, rule-set version/hash; finished run status; nullable duration in milliseconds and UTC start/completion timestamps; UTC creation timestamp; original changed-file and omitted-file counts; saved warnings and disclaimer.
- `static_findings`: UUID primary key; run foreign key; head/baseline side and immutable revision; rule ID; file path and line/column range; nullable original Semgrep severity and nullable normalized application severity; trusted message; coverage status and explicit `not_assessed` change attribution.
- `static_analyzed_files`: UUID primary key; run foreign key; original/previous paths, change status, nullable language; revision side and nullable SHA; analyzed/skipped/not-present/error status; nullable reason and content SHA-256.

Child foreign keys use `ON DELETE CASCADE`; ORM relationships cascade owned child records. Indexes support repository/PR lookup, deterministic newest-first history (`created_at DESC, id DESC`), and child lookup by run/revision/severity. Constraints validate statuses, positive locations, nonnegative timing/counts, hash/revision lengths, required identity fields and consistent baseline availability. The service also validates that child revisions match the corresponding head/baseline SHA before writing.

File paths are text rather than a truncated 512-character field: retrieval intentionally reports oversized excluded paths, and saving coverage must not silently lose those records. No unique path constraint is imposed because redacted excluded paths or baseline aliases may legitimately repeat; each coverage record retains its own UUID. File counts are not reconstructed from the number of head-plus-baseline records.

No source content, full diff, raw scanner output, arbitrary scanner messages, credentials, or AI result is stored. Original severity is captured from Semgrep output when supplied; a missing value is null, never inferred from normalized severity. Unknown duration, timestamps, baseline, skip reasons or hashes remain null. Existing pre-persistence live scans are not backfilled or fabricated.

## Transaction and failure behavior

`StaticAnalysisRepository` only issues queries and flushes new records. `StaticPersistenceService` owns the session and commit. The run, both revisions' findings, and all file coverage are saved atomically; failed flushes/commits close the session and roll back the whole transaction. Zero findings is a valid saved run.

Before any GitHub request or scanner invocation, the POST endpoint checks server identity, migration revision and table availability. No database session remains open while retrieval/scanning runs. It accepts the three normal completed-request statuses from Step 13.1 (`completed`, `partial`, `unavailable`), retaining their meaning. An exception from retrieval/scanning is not saved as a misleading empty successful run. There is no automatic retry or fallback scan.

If storage is not ready, the API returns sanitized HTTP 503 and no static scan starts. If storage fails after a scan finishes, the API returns sanitized HTTP 503 explaining that results could not be saved. Nothing is partially saved, no scan ID is returned, and no automatic retry occurs. History endpoints return sanitized 503 for unavailable storage and 404 for an unknown scan UUID.

## API contracts

### Start and save a static analysis

`POST /api/static-analyses`

```json
{"url":"https://github.com/owner/repository/pull/1"}
```

After an approved live request and a successful commit, HTTP 200 retains the Step 13.1 response fields, and adds:

```json
{
  "scan_id": "00000000-0000-0000-0000-000000000001",
  "duration_ms": 1234,
  "started_at": "2026-11-14T12:00:00Z",
  "completed_at": "2026-11-14T12:00:01.234Z"
}
```

This is a synthetic excerpt, not a database record. `Location` points to `/api/static-analyses/{scan_id}`. Each finding can additionally include nullable `original_severity`. Duration measures retrieval and analysis using a monotonic clock; it excludes database preflight/save overhead. UTC timestamps are measured separately and never used to invent elapsed duration. A returned successful POST always contains a non-null committed scan UUID.

### Static history

`GET /api/static-analyses?limit=20&offset=0`

Returns `{items, total, limit, offset}`. Limits are 1–100; offset is 0–100000. Items contain run identity, SHA metadata, engine/rules versions, status, timing, creation timestamp, source-list counts, `finding_count` (head only), and `baseline_finding_count`. Counts remain separate across revisions. Ordering is creation timestamp descending, then UUID descending. No source retrieval, scan, or write occurs.

### Saved details

`GET /api/static-analyses/{scan_id}`

Returns the run summary plus stored warnings/disclaimer and child `findings` and `files`, each with a stable child UUID and explicit `revision_side`. Stored findings expose both `original_severity` and nullable `normalized_severity`. Detail findings combine both sides into one list ordered head first, then baseline; they are not combined into one issue count. Missing metadata remains null. Refreshing a saved URL never starts a scan.

AI analysis/history/comparison API contracts and provider constraints are unchanged. The existing CORS configuration already exposes the `Location` header.

## Migration review and activation

Revision: `0003_static_analysis`, parent: `0002_anthropic_provider`. It creates only the three new static tables, two cascading foreign keys, constraints and indexes. It contains no AI table changes or data update/delete/backfill. Alembic additionally advances its own revision marker when a migration is applied.

AI readiness now accepts `0003_static_analysis` alongside its previous supported revisions; Anthropic still requires at least its provider migration. Static readiness requires exactly the new supported revision and validates its tables. Unknown future revisions remain rejected until intentionally supported. The existing target validation still requires `pr_review_assistant`, role `pr_review_app`, PostgreSQL 18, localhost port 5433. PostgreSQL 14 remains outside this workflow.

Do not run an upgrade before approval. After explicit approval, verify the target and current revision, stop on unexpected static tables or migration conflicts, then apply the normal Alembic upgrade. Verify tables/constraints and synthetic inserts using rollback, followed by a backend restart preserving all AI-enabled flags as false. A downgrade is destructive to static history and is not authorized by this implementation task; its presence in the revision is for migration completeness only.

## Isolated verification

**206 backend tests passed**, including all previous 185 and 21 new persistence/migration/API tests. Tests cover atomic rollback after flush/commit/constraint failures, zero findings, separate head/baseline findings, original versus normalized severity, null metadata, skipped coverage, long/redacted paths, cascading foreign keys, readiness, deterministic pagination, committed IDs and Location headers, read-only queries, and safe errors without retries. The initial-schema SQL test now explicitly targets `0001_initial_schema`; the new migration has its own independent tests.

The new upgrade and downgrade executed against a disposable in-memory SQLite database and were checked against the ORM columns, foreign keys and indexes. PostgreSQL migration SQL was rendered and checked offline for additive-only operations. After explicit approval, the upgrade executed successfully on the verified local PostgreSQL 18 target. Columns, primary/foreign keys, cascading relationships, check constraints, indexes, each application SELECT/INSERT/UPDATE/DELETE privilege, Alembic revision, and absence of unexpected schema drift were verified. The application role remained non-superuser without CREATEDB or CREATEROLE. No new dependency was needed.

Run the backend suite using the existing environment and installed local scanner:

```bash
cd backend
PYTHON_DOTENV_DISABLED=1 OPENAI_ANALYSIS_ENABLED=false ANTHROPIC_ANALYSIS_ENABLED=false GEMINI_ANALYSIS_ENABLED=false .venv/bin/python -B -m unittest discover -s tests -v
```

All GitHub/provider responses in tests are mocked; real Semgrep tests use only synthetic local fixtures. Implementation verification blocked Python socket connections, kept dotenv loading disabled and all AI flags false. No live GitHub scan, AI request, frontend change, credential inspection, commit or push was performed.
