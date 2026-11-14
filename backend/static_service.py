"""Static-only orchestration: no provider calls, persistence, or background jobs."""

import asyncio
import threading
from datetime import datetime, timezone
import time

from github_service import Settings
from static_analyzer import SemgrepAnalyzer, StaticAnalyzer
from static_schemas import StaticAnalysisResponse
from static_source import StaticError, StaticSourceService

static_guard = threading.Lock()


class StaticAnalysisService:
    def __init__(self, source: StaticSourceService, analyzer: StaticAnalyzer):
        self.source, self.analyzer = source, analyzer

    async def analyze(self, url: str) -> StaticAnalysisResponse:
        if not static_guard.acquire(blocking=False):
            raise StaticError(429, 'A static analysis is already running. Try again after it finishes.')
        try:
            started_at, started = datetime.now(timezone.utc), time.monotonic()
            async with asyncio.timeout(110):
                snapshot = await self.source.fetch(url)
                head = await self.analyzer.scan(snapshot.head_sources, snapshot.head_sha)
                baseline = await self.analyzer.scan(snapshot.baseline_sources, snapshot.baseline_sha or snapshot.base_sha)
                for row in snapshot.files:
                    if row.status != 'analyzed': continue
                    scan = head if row.revision_side == 'head' else baseline
                    if row.file_path in scan.error_files:
                        row.status, row.reason = 'error', 'Parser or rule errors; analysis is incomplete.'
                    elif row.file_path not in scan.scanned_files:
                        row.status, row.reason = 'skipped', 'Scanner did not confirm that this file was analyzed.'
                warnings = snapshot.warnings + head.warnings + baseline.warnings
                partial = bool(warnings or snapshot.files_not_retrieved or any(f.status in {'skipped', 'error'} for f in snapshot.files))
                analyzed = any(f.status == 'analyzed' and f.revision_side == 'head' for f in snapshot.files)
                return StaticAnalysisResponse(repository=snapshot.repository, pr_number=snapshot.pr_number,
                    started_at=started_at, completed_at=datetime.now(timezone.utc), duration_ms=int((time.monotonic()-started)*1000),
                    head_repository=snapshot.head_repository, head_sha=snapshot.head_sha, base_sha=snapshot.base_sha,
                    baseline_sha=snapshot.baseline_sha, baseline_status='available' if snapshot.baseline_sha else 'unavailable',
                    engine_version=self.analyzer.version, rules_version=self.analyzer.rules_version, rules_sha256=self.analyzer.rules_hash,
                    status='partial' if partial and analyzed else 'completed' if analyzed else 'unavailable',
                    changed_files=snapshot.changed_files, files_not_retrieved=snapshot.files_not_retrieved,
                    files=snapshot.files, findings=head.findings, baseline_findings=baseline.findings, warnings=warnings)
        except TimeoutError:
            raise StaticError(504, 'Static analysis exceeded its overall deadline.') from None
        finally:
            static_guard.release()


def get_static_service() -> StaticAnalysisService:
    return StaticAnalysisService(StaticSourceService(Settings.from_environment()), SemgrepAnalyzer())
