"""Analyzer protocol and bounded local CE adapter. Never execute downloaded code."""

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import signal
import tempfile
from typing import Protocol

from static_schemas import StaticFinding
from static_source import MAX_SOURCE_BYTES, MAX_FILE_BYTES, MAX_SOURCE_FILES, StaticError, eligible_path, LANGUAGES
from review_common import SENSITIVE_CONTENT

BACKEND = Path(__file__).resolve().parent
VERSION = '1.185.0'
RULES_VERSION = 'capstone-static-v1'
RULES = BACKEND / 'static_rules' / 'rules.json'
SCANNER_PYTHON = BACKEND / '.tools' / 'semgrep' / 'bin' / 'python'
WORKSPACES = BACKEND / '.tools' / 'static-workspaces'
MAX_OUTPUT_BYTES = 2_000_000
MAX_FINDINGS = 200


@dataclass
class AnalyzerResult:
    findings: list[StaticFinding] = field(default_factory=list)
    scanned_files: set[str] = field(default_factory=set)
    error_files: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


class StaticAnalyzer(Protocol):
    version: str
    rules_hash: str
    rules_version: str
    async def scan(self, sources: dict[str, str], revision: str) -> AnalyzerResult: ...


def scanner_environment(workspace: Path) -> dict[str, str]:
    """Allowlist only. No inherited HOME, credentials, proxy, PYTHONPATH or config."""
    return {
        'PATH': '/usr/bin:/bin', 'HOME': str(workspace / 'home'), 'TMPDIR': str(workspace / 'tmp'),
        'XDG_CONFIG_HOME': str(workspace / 'home'), 'XDG_CACHE_HOME': str(workspace / 'home'),
        'LANG': 'en_US.UTF-8', 'LC_ALL': 'en_US.UTF-8',
        'SEMGREP_SEND_METRICS': 'off', 'SEMGREP_ENABLE_VERSION_CHECK': '0',
        'SEMGREP_SETTINGS_FILE': str(workspace / 'home' / 'settings.yml'),
        'OTEL_SDK_DISABLED': 'true', 'PYTHON_DOTENV_DISABLED': '1',
    }


async def run_scanner(arguments: list[str], workspace: Path) -> bytes:
    """Hard wall clock/output limits; terminate the process group on any failure."""
    launcher = (
        'import os,resource,sys; '
        'resource.setrlimit(resource.RLIMIT_CPU,(30,30)); '
        'resource.setrlimit(resource.RLIMIT_FSIZE,(4000000,4000000)); '
        'resource.setrlimit(resource.RLIMIT_NOFILE,(128,128)); '
        'from semgrep.console_scripts.entrypoint import main; '
        'sys.argv[0]="semgrep"; sys.exit(main())'
    )
    process = None
    tasks = []
    try:
        process = await asyncio.create_subprocess_exec(str(SCANNER_PYTHON), '-I', '-c', launcher, *arguments,
            cwd=workspace, env=scanner_environment(workspace), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True)

        async def read(stream):
            result = bytearray()
            while chunk := await stream.read(65536):
                if len(result) + len(chunk) > MAX_OUTPUT_BYTES:
                    raise StaticError(502, 'Static analyzer output limit exceeded.')
                result.extend(chunk)
            return bytes(result)

        tasks = [asyncio.create_task(read(process.stdout)), asyncio.create_task(read(process.stderr))]
        async with asyncio.timeout(30):
            stdout, _ = await asyncio.gather(*tasks)
            code = await process.wait()
        if code not in {0, 1}:
            raise StaticError(503, 'Static analyzer failed; diagnostics suppressed.')
        return stdout
    except TimeoutError:
        raise StaticError(504, 'Static analyzer exceeded its 30-second deadline.') from None
    except OSError:
        raise StaticError(503, 'Pinned local Semgrep is unavailable.') from None
    finally:
        if process:
            # Also terminate descendants after the parent exits.
            try: os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            await process.wait()
        for task in tasks:
            if not task.done(): task.cancel()
        if tasks: await asyncio.gather(*tasks, return_exceptions=True)


class SemgrepAnalyzer:
    version = VERSION
    rules_version = RULES_VERSION

    def __init__(self):
        if not SCANNER_PYTHON.is_file():
            raise StaticError(503, 'Install the pinned local Semgrep tool environment before scanning.')
        self.rules_bytes = RULES.read_bytes()
        self.rules_hash = hashlib.sha256(self.rules_bytes).hexdigest()
        self.catalog = {rule['id']: rule for rule in json.loads(self.rules_bytes)['rules']}

    async def scan(self, sources: dict[str, str], revision: str) -> AnalyzerResult:
        if len(sources) > MAX_SOURCE_FILES or sum(len(s.encode()) for s in sources.values()) > MAX_SOURCE_BYTES:
            raise StaticError(422, 'Static analyzer source limits exceeded.')
        if len({p.casefold() for p in sources}) != len(sources) or any(not eligible_path(p) or Path(p).suffix.lower() not in LANGUAGES
               or len(s.encode()) > MAX_FILE_BYTES or '\0' in s or SENSITIVE_CONTENT.search(s) for p, s in sources.items()):
            raise StaticError(422, 'Static analyzer received unsafe or unsuitable source input.')
        if not sources: return AnalyzerResult()
        WORKSPACES.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix='scan-', dir=WORKSPACES) as temporary:
            root = Path(temporary)
            for name in ('home', 'tmp', 'targets'): (root / name).mkdir(mode=0o700)
            # Copy only application-owned rules, never source-repository configuration.
            (root / 'rules.json').write_bytes(self.rules_bytes)
            for path, content in sources.items():
                target = root / 'targets' / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding='utf-8')
            arguments = ['scan', '--config', 'rules.json', '--json', '--quiet', '--metrics=off',
                '--disable-version-check', '--oss-only', '--disable-nosem', '--no-git-ignore',
                '--jobs', '1', '--max-memory', '512', '--timeout', '3', '--timeout-threshold', '1',
                '--max-target-bytes', str(MAX_FILE_BYTES), '--no-rewrite-rule-ids', 'targets']
            raw = await run_scanner(arguments, root)
            return self.normalize(raw, sources, revision)

    def normalize(self, raw: bytes, sources: dict[str, str], revision: str) -> AnalyzerResult:
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or data.get('version') != VERSION:
                raise ValueError()
            matches, errors, paths = data['results'], data['errors'], data['paths']['scanned']
            if not isinstance(matches, list) or not isinstance(errors, list) or not isinstance(paths, list):
                raise ValueError()

            def source_path(path):
                if not isinstance(path, str) or not path.startswith('targets/') or path[8:] not in sources:
                    raise ValueError()
                return path[8:]

            scanned = {source_path(path) for path in paths}
            result = AnalyzerResult(scanned_files=scanned)
            if errors:
                # Do not echo parser messages/snippets: they can contain repository code.
                result.warnings.append('Semgrep reported parser or rule errors; results may be incomplete.')
                result.error_files = set(sources)  # conservative: rule errors can be global
            if len(matches) > MAX_FINDINGS:
                result.warnings.append('Static finding count limit reached; additional findings omitted.')
            seen = set()
            for match in matches[:MAX_FINDINGS]:
                path = source_path(match['path'])
                rule_id = match['check_id']
                if rule_id not in self.catalog or path not in scanned: raise ValueError()
                rule = self.catalog[rule_id]
                original_severity = match.get('extra', {}).get('severity')
                if original_severity not in {None, 'INFO', 'WARNING', 'ERROR'}: raise ValueError()
                start, end = match['start'], match['end']
                values = [start['line'], end['line'], start['col'], end['col']]
                if any(type(v) is not int or v < 1 for v in values) or end['line'] < start['line'] \
                    or end['line'] > len(sources[path].splitlines()): raise ValueError()
                key = path, rule_id, *values
                if key in seen: continue
                seen.add(key)
                result.findings.append(StaticFinding(file_path=path, rule_id=rule_id,
                    severity=rule['metadata']['normalized_severity'], original_severity=original_severity, message=rule['message'],
                    start_line=start['line'], end_line=end['line'], start_column=start['col'], end_column=end['col'],
                    analysis_revision=revision, coverage_status='parser_or_rule_errors' if errors else 'complete_file'))
            result.findings.sort(key=lambda f: (f.file_path, f.start_line, f.start_column, f.rule_id))
            return result
        except (ValueError, KeyError, TypeError, AttributeError):
            raise StaticError(502, 'Static analyzer returned invalid or incompatible output.') from None
