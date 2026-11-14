"""Bounded immutable GitHub source retrieval, independent of AI diff preparation."""

import asyncio
import base64
from dataclasses import dataclass, field
import hashlib
import json
from pathlib import PurePosixPath
import re

import httpx

from github_service import Settings, MAX_FILES, PAGE_SIZE
from review_common import SENSITIVE_CONTENT
from schemas import parse_pull_request_url
from static_schemas import StaticFileCoverage

LANGUAGES = {'.py': 'Python', '.js': 'JavaScript', '.jsx': 'JavaScript',
             '.ts': 'TypeScript', '.tsx': 'TypeScript', '.java': 'Java', '.cs': 'C#'}
MAX_SOURCE_FILES = 20
MAX_FILE_BYTES = 250_000
MAX_SOURCE_BYTES = 5_000_000  # shared between head and baseline
MAX_REQUESTS = 120
MAX_RESPONSE_BYTES = 2_000_000
MAX_HTTP_BYTES = 20_000_000
SHA = re.compile(r'^[0-9a-f]{40}$')
REPOSITORY = re.compile(r'^[A-Za-z0-9-]{1,100}/[A-Za-z0-9_.-]{1,100}$')


class StaticError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code, self.message = status_code, message
        super().__init__(message)


def safe_path(value: object) -> bool:
    if not isinstance(value, str) or not value or len(value) > 512 or '\\' in value:
        return False
    parts = value.split('/')
    return len(parts) <= 10 and all(p and p not in {'.', '..'} and not p.startswith('.')
        and not any(ord(c) < 32 or ord(c) > 126 for c in p) for p in parts)


def eligible_path(path: str) -> bool:
    if not safe_path(path):
        return False
    parts = [p.lower() for p in path.split('/')]
    return not any(p in {'node_modules', 'vendor', 'dist', 'build', 'secrets', 'credentials'} for p in parts) \
        and '.min.' not in path.lower() and not SENSITIVE_CONTENT.search(path)


def valid_sha(value: object) -> str:
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise StaticError(502, 'GitHub returned an invalid immutable revision.')
    return value


def repo_identity(value: object) -> str:
    if not isinstance(value, dict) or value.get('private') is not False:
        raise StaticError(403, 'Only public head and base repositories are supported.')
    name = value.get('full_name')
    if not isinstance(name, str) or not REPOSITORY.fullmatch(name) or name.split('/')[1] in {'.', '..'}:
        raise StaticError(502, 'GitHub returned an invalid repository identity.')
    return name


@dataclass
class SourceSnapshot:
    repository: str
    pr_number: int
    head_repository: str
    head_sha: str
    base_sha: str
    baseline_sha: str | None
    changed_files: int
    files_not_retrieved: int
    files: list[StaticFileCoverage] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    head_sources: dict[str, str] = field(default_factory=dict, repr=False)
    baseline_sources: dict[str, str] = field(default_factory=dict, repr=False)


class StaticSourceService:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings, self.transport = settings, transport
        self.requests = self.http_bytes = self.source_bytes = 0
        self.trees: dict[tuple[str, str], list[dict]] = {}

    async def get(self, client: httpx.AsyncClient, path: str, **params) -> object:
        if self.requests >= MAX_REQUESTS:
            raise StaticError(422, 'Static retrieval request limit reached.')
        self.requests += 1
        try:
            async with client.stream('GET', path, params=params) as response:
                if response.status_code != 200:
                    if response.status_code == 404:
                        raise StaticError(404, 'Public GitHub source or pull request not found.')
                    if response.status_code == 429 or response.status_code == 403 and (
                        response.headers.get('x-ratelimit-remaining') == '0' or 'retry-after' in response.headers):
                        raise StaticError(429, 'GitHub rate limit reached.')
                    raise StaticError(502, 'GitHub source retrieval failed.')
                payload = bytearray()
                async for chunk in response.aiter_bytes():
                    self.http_bytes += len(chunk)
                    if len(payload) + len(chunk) > MAX_RESPONSE_BYTES or self.http_bytes > MAX_HTTP_BYTES:
                        raise StaticError(422, 'GitHub response size limit reached.')
                    payload.extend(chunk)
                try:
                    return json.loads(payload)
                except (ValueError, UnicodeError):
                    raise StaticError(502, 'GitHub returned invalid source metadata.') from None
        except httpx.TimeoutException:
            raise StaticError(504, 'GitHub source retrieval timed out.') from None
        except httpx.RequestError:
            raise StaticError(502, 'GitHub source retrieval is unavailable.') from None

    async def tree(self, client, repo: str, sha: str) -> list[dict]:
        key = repo, sha
        if key not in self.trees:
            data = await self.get(client, f'/repos/{repo}/git/trees/{sha}')
            if not isinstance(data, dict) or data.get('truncated') is not False or not isinstance(data.get('tree'), list):
                raise StaticError(422, 'GitHub directory listing is incomplete.')
            self.trees[key] = data['tree']
        return self.trees[key]

    async def root_tree(self, client, repo, sha):
        data = await self.get(client, f'/repos/{repo}/git/commits/{sha}')
        if not isinstance(data, dict) or data.get('sha') != sha or not isinstance(data.get('tree'), dict):
            raise StaticError(502, 'GitHub returned inconsistent commit metadata.')
        return valid_sha(data['tree'].get('sha'))

    async def source(self, client, repo, root, path) -> str:
        """Traverse immutable trees, rejecting symlinks/submodules before reading blobs."""
        tree_sha = root
        parts = path.split('/')
        entry = None
        for index, part in enumerate(parts):
            entries = await self.tree(client, repo, tree_sha)
            matches = [item for item in entries if isinstance(item, dict) and item.get('path') == part]
            if len(matches) != 1:
                raise StaticError(404, 'File is absent from the pinned revision.')
            entry = matches[0]
            if index < len(parts) - 1:
                if entry.get('mode') != '040000' or entry.get('type') != 'tree':
                    raise StaticError(422, 'Symlink or non-directory source path excluded.')
                tree_sha = valid_sha(entry.get('sha'))
            elif entry.get('mode') not in {'100644', '100755'} or entry.get('type') != 'blob':
                raise StaticError(422, 'Symlink, submodule, or non-regular file excluded.')
        size = entry.get('size')
        if type(size) is not int or size < 0 or size > MAX_FILE_BYTES or self.source_bytes + size > MAX_SOURCE_BYTES:
            raise StaticError(422, 'Source file or total source size limit reached.')
        blob_sha = valid_sha(entry.get('sha'))
        data = await self.get(client, f'/repos/{repo}/git/blobs/{blob_sha}')
        if not isinstance(data, dict) or data.get('encoding') != 'base64' or data.get('sha') != blob_sha or data.get('size') != size:
            raise StaticError(502, 'GitHub returned inconsistent source content.')
        try:
            raw = base64.b64decode(''.join(data['content'].split()), validate=True)
            if len(raw) != size or hashlib.sha1(b'blob ' + str(size).encode() + b'\0' + raw).hexdigest() != blob_sha:
                raise ValueError()
            text = raw.decode('utf-8')
        except (KeyError, TypeError, AttributeError, ValueError, UnicodeError):
            raise StaticError(422, 'Source content is invalid, binary, or not UTF-8.') from None
        self.source_bytes += size
        if '\0' in text or text.startswith('version https://git-lfs.github.com/spec/v1'):
            raise StaticError(422, 'Binary or Git LFS pointer excluded.')
        if SENSITIVE_CONTENT.search(text):
            raise StaticError(422, 'Potential credential content excluded.')
        return text

    async def fetch(self, url: str) -> SourceSnapshot:
        try:
            async with asyncio.timeout(45):
                return await self._fetch(url)
        except TimeoutError:
            raise StaticError(504, 'Static source retrieval exceeded its total deadline.') from None

    async def _fetch(self, url: str) -> SourceSnapshot:
        owner, name, number = parse_pull_request_url(url)
        pr_path = f'/repos/{owner}/{name}/pulls/{number}'
        headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
                   'User-Agent': 'ai-pr-review-assistant-static'}
        if self.settings.token:
            headers['Authorization'] = f'Bearer {self.settings.token}'
        async with httpx.AsyncClient(base_url='https://api.github.com', headers=headers,
            timeout=self.settings.timeout_seconds, follow_redirects=False, trust_env=False, transport=self.transport) as client:
            metadata = await self.get(client, pr_path)
            try:
                repo = repo_identity(metadata['base']['repo'])
                head_repo = repo_identity(metadata['head']['repo'])
                head, base = valid_sha(metadata['head']['sha']), valid_sha(metadata['base']['sha'])
                total = metadata['changed_files']
                if metadata['number'] != number or repo.lower() != f'{owner}/{name}'.lower() or type(total) is not int or total < 0:
                    raise ValueError()
            except (KeyError, TypeError, ValueError):
                raise StaticError(502, 'GitHub returned incomplete pull request metadata.') from None
            snapshot = SourceSnapshot(repo, number, head_repo, head, base, None, total, 0)
            files = []
            seen = set()
            for page in range(1, MAX_FILES // PAGE_SIZE + 1):
                if len(files) >= total:
                    break
                data = await self.get(client, pr_path + '/files', per_page=PAGE_SIZE, page=page)
                if not isinstance(data, list) or len(data) > PAGE_SIZE:
                    raise StaticError(502, 'GitHub returned invalid changed-file metadata.')
                for item in data:
                    if not isinstance(item, dict) or not isinstance(item.get('filename'), str) or not isinstance(item.get('status'), str):
                        raise StaticError(502, 'GitHub returned invalid changed-file metadata.')
                    if item['filename'] in seen:
                        raise StaticError(409, 'Changed-file listing is inconsistent; try again later.')
                    seen.add(item['filename'])
                    files.append(item)
                if len(data) < PAGE_SIZE:
                    break
            snapshot.files_not_retrieved = max(0, total - len(files))
            if snapshot.files_not_retrieved:
                snapshot.warnings.append('Changed-file list is incomplete; at most 200 files are retrieved.')
            # The files endpoint is mutable. Do not scan a mixed-revision response.
            latest = await self.get(client, pr_path)
            try:
                if (latest['head']['sha'] != head or latest['base']['sha'] != base or latest['changed_files'] != total
                    or repo_identity(latest['head']['repo']) != head_repo or repo_identity(latest['base']['repo']) != repo):
                    raise StaticError(409, 'Pull request changed during retrieval; try again later.')
            except (KeyError, TypeError):
                raise StaticError(502, 'GitHub returned incomplete pull request metadata.') from None
            head_root = await self.root_tree(client, head_repo, head)
            selected = []
            # macOS commonly uses a case-insensitive filesystem. Do not materialize aliases.
            path_counts: dict[str, int] = {}
            for item in files:
                key = item['filename'].casefold()
                path_counts[key] = path_counts.get(key, 0) + 1
            for item in files:
                path, status = item['filename'], item['status']
                language = LANGUAGES.get(PurePosixPath(path).suffix.lower())
                previous = item.get('previous_filename') if status == 'renamed' else None
                reason = None
                if not eligible_path(path): reason = 'Unsafe, sensitive, or generated file path excluded.'
                elif path_counts[path.casefold()] > 1: reason = 'Case-colliding source paths excluded.'
                elif language is None: reason = 'Unsupported source language.'
                elif status not in {'added', 'modified', 'removed', 'renamed', 'copied'}: reason = 'Unsupported GitHub change status.'
                elif status == 'renamed' and not eligible_path(previous or ''): reason = 'Unsafe or missing previous filename.'
                elif len(selected) >= MAX_SOURCE_FILES: reason = 'Static source file-count limit reached.'
                record = StaticFileCoverage(file_path='[excluded-path]' if SENSITIVE_CONTENT.search(path) else path,
                    previous_path=previous if isinstance(previous, str) and not SENSITIVE_CONTENT.search(previous) else None,
                    change_status=status, language=language, revision_side='head', analysis_revision=head,
                    status='skipped' if reason else 'not_present' if status == 'removed' else 'analyzed',
                    reason=reason or ('File deleted in head revision.' if status == 'removed' else None))
                snapshot.files.append(record)
                if reason: continue
                selected.append(item)
                if status == 'removed': continue
                try:
                    text = await self.source(client, head_repo, head_root, path)
                    snapshot.head_sources[path] = text
                    record.content_sha256 = hashlib.sha256(text.encode()).hexdigest()
                except StaticError as error:
                    record.status, record.reason = 'skipped', error.message
            # Baseline is best effort and fetched after head so it cannot consume the head budget.
            baseline_root = None
            try:
                data = await self.get(client, f'/repos/{repo}/compare/{base}...{head}', per_page=1)
                snapshot.baseline_sha = valid_sha(data['merge_base_commit']['sha'])
                baseline_root = await self.root_tree(client, repo, snapshot.baseline_sha)
            except (StaticError, KeyError, TypeError):
                snapshot.baseline_sha = None
                snapshot.warnings.append('Comparison merge-base is unavailable; baseline coverage is unknown.')
            baseline_counts: dict[str, int] = {}
            for item in selected:
                old_path = item.get('previous_filename', item['filename']) if item['status'] == 'renamed' else item['filename']
                if item['status'] not in {'added', 'copied'}:
                    baseline_counts[old_path.casefold()] = baseline_counts.get(old_path.casefold(), 0) + 1
            for item in selected:
                path, status = item['filename'], item['status']
                old_path = item.get('previous_filename', path) if status == 'renamed' else path
                record = StaticFileCoverage(file_path=old_path, change_status=status,
                    language=LANGUAGES.get(PurePosixPath(old_path).suffix.lower()), revision_side='baseline',
                    analysis_revision=snapshot.baseline_sha, status='skipped')
                snapshot.files.append(record)
                if status in {'added', 'copied'}:
                    record.status, record.reason = 'not_present', 'No corresponding baseline file for this change.'
                elif not baseline_root:
                    record.reason = 'Comparison merge-base unavailable.'
                elif baseline_counts.get(old_path.casefold(), 0) > 1:
                    record.reason = 'Case-colliding baseline source paths excluded.'
                elif record.language is None:
                    record.reason = 'Previous filename has an unsupported source language.'
                else:
                    try:
                        text = await self.source(client, repo, baseline_root, old_path)
                        snapshot.baseline_sources[old_path] = text
                        record.status, record.content_sha256 = 'analyzed', hashlib.sha256(text.encode()).hexdigest()
                    except StaticError as error:
                        record.reason = error.message
            return snapshot
