"""Offline synthetic retrieval, runner, orchestration and real CE fixture tests."""

import asyncio
import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx

from github_service import Settings
from static_analyzer import AnalyzerResult, SemgrepAnalyzer, VERSION, WORKSPACES, scanner_environment, run_scanner
from static_service import StaticAnalysisService, static_guard
from static_source import SourceSnapshot, StaticError, StaticSourceService, safe_path
from auth_support import sign_in

HEAD, BASE, MERGE = 'a'*40, 'b'*40, 'c'*40
HEAD_TREE, BASE_TREE = 'd'*40, 'e'*40
URL = 'https://github.com/example/project/pull/1'


class FakeGitHub:
    """Official-host-only responses; content hashes are real Git blob hashes."""
    def __init__(self):
        self.metadata = {'number': 1, 'changed_files': 1,
            'head': {'sha': HEAD, 'repo': {'private': False, 'full_name': 'fork/project'}},
            'base': {'sha': BASE, 'repo': {'private': False, 'full_name': 'example/project'}}}
        self.files = [{'filename': 'app.py', 'status': 'modified', 'patch': 'INCOMPLETE PATCH MUST NEVER BE SCANNED'}]
        self.head = {'app.py': 'result = eval(value)\n'}
        self.baseline = {'app.py': 'result = value\n'}
        self.modes = {}
        self.override = None
        self.requests = []
        self.metadata_reads = 0

    @staticmethod
    def blob(text):
        raw = text.encode()
        sha = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
        return sha, {'sha': sha, 'size': len(raw), 'encoding': 'base64', 'content': base64.b64encode(raw).decode()}

    def handle(self, request):
        assert request.url.host == 'api.github.com' and request.method == 'GET'
        self.requests.append(request)
        path = request.url.path
        if self.override:
            response = self.override(request)
            if response is not None: return response
        if path.endswith('/pulls/1'):
            self.metadata_reads += 1
            return httpx.Response(200, json=self.metadata)
        if path.endswith('/pulls/1/files'):
            page = int(request.url.params.get('page', 1))
            return httpx.Response(200, json=self.files[(page-1)*100:page*100])
        if '/compare/' in path:
            assert f'{BASE}...{HEAD}' in path
            return httpx.Response(200, json={'merge_base_commit': {'sha': MERGE}})
        if '/git/commits/' in path:
            sha = path.rsplit('/',1)[1]
            return httpx.Response(200, json={'sha': sha, 'tree': {'sha': HEAD_TREE if sha == HEAD else BASE_TREE}})
        if '/git/trees/' in path:
            sources = self.head if path.startswith('/repos/fork/project/') else self.baseline
            return httpx.Response(200, json={'truncated': False, 'tree': [
                {'path': name, 'mode': self.modes.get(name, '100644'), 'type': 'blob',
                 'sha': self.blob(text)[0], 'size': len(text.encode())} for name,text in sources.items()]})
        if '/git/blobs/' in path:
            sources = self.head if path.startswith('/repos/fork/project/') else self.baseline
            for text in sources.values():
                sha, blob = self.blob(text)
                if path.endswith(sha): return httpx.Response(200, json=blob)
        raise AssertionError('Unexpected synthetic GitHub path: ' + path)

    def service(self):
        return StaticSourceService(Settings(), httpx.MockTransport(self.handle))


class SourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_immutable_fork_files_and_merge_base_not_patch(self):
        github = FakeGitHub()
        result = await github.service().fetch(URL)
        self.assertEqual(result.head_sources, github.head)
        self.assertEqual(result.baseline_sources, github.baseline)
        self.assertEqual(result.baseline_sha, MERGE)
        self.assertEqual(result.head_repository, 'fork/project')
        self.assertTrue(any('/fork/project/git/commits/' + HEAD in str(r.url) for r in github.requests))
        self.assertTrue(all(r.url.host == 'api.github.com' for r in github.requests))
        self.assertNotIn('INCOMPLETE', repr(result.head_sources))

    async def test_renamed_and_deleted_files_have_correct_revisions(self):
        github = FakeGitHub()
        github.metadata['changed_files'] = 2
        github.files = [{'filename':'new.py','previous_filename':'old.py','status':'renamed'}, {'filename':'gone.py','status':'removed'}]
        github.head = {'new.py':'x = 1\n'}; github.baseline = {'old.py':'x = 0\n','gone.py':'y = 2\n'}
        result = await github.service().fetch(URL)
        self.assertEqual(set(result.head_sources), {'new.py'})
        self.assertEqual(set(result.baseline_sources), {'old.py','gone.py'})
        deleted = next(r for r in result.files if r.file_path == 'gone.py' and r.revision_side == 'head')
        self.assertEqual(deleted.status,'not_present')

    async def test_added_file_has_expected_baseline_absence(self):
        github=FakeGitHub(); github.files[0]['status']='added'
        result=await github.service().fetch(URL)
        self.assertEqual(result.baseline_sources,{})
        self.assertEqual(result.files[-1].status,'not_present')

    async def test_unsafe_paths_and_unsupported_languages_not_requested(self):
        github=FakeGitHub(); github.metadata['changed_files']=5
        github.files=[{'filename':p,'status':'modified'} for p in ['../app.py','.env','config.txt','node_modules/a.js','bad\\a.py']]
        result=await github.service().fetch(URL)
        self.assertFalse(result.head_sources)
        self.assertTrue(all(r.status=='skipped' for r in result.files))
        self.assertFalse(any('/git/blobs/' in str(r.url) for r in github.requests))

    async def test_symlinks_submodules_and_large_files_are_skipped(self):
        for mode in ['120000','160000']:
            github=FakeGitHub(); github.modes['app.py']=mode
            result=await github.service().fetch(URL)
            self.assertEqual(result.files[0].status,'skipped')
            self.assertNotIn('app.py',result.head_sources)
        github=FakeGitHub(); github.head['app.py']='x'*250001
        result=await github.service().fetch(URL)
        self.assertIn('size limit',result.files[0].reason)

    async def test_binary_lfs_and_potential_credentials_excluded(self):
        for text in ['x\0y', 'version https://git-lfs.github.com/spec/v1\n', 'password = "synthetic-placeholder-only"\n']:
            github=FakeGitHub(); github.head['app.py']=text
            result=await github.service().fetch(URL)
            self.assertNotIn('app.py',result.head_sources)
            self.assertNotIn(text,result.model_dump_json() if hasattr(result,'model_dump_json') else repr(result.files))

    async def test_content_hash_mismatch_not_scanned(self):
        github=FakeGitHub()
        def override(r):
            if '/git/blobs/' in r.url.path and '/fork/' in r.url.path:
                _,blob=github.blob(github.head['app.py']); blob['content']=base64.b64encode(b'BAD').decode()
                return httpx.Response(200,json=blob)
        github.override=override
        result=await github.service().fetch(URL)
        self.assertFalse(result.head_sources)

    async def test_pr_change_is_rejected_without_mixed_revision_scan(self):
        github=FakeGitHub()
        def override(r):
            if r.url.path.endswith('/pulls/1') and github.metadata_reads:
                data=deepcopy(github.metadata);data['head']['sha']='f'*40
                return httpx.Response(200,json=data)
        github.override=override
        with self.assertRaises(StaticError) as error: await github.service().fetch(URL)
        self.assertEqual(error.exception.status_code,409)

    async def test_private_or_deleted_fork_and_invalid_revision_rejected(self):
        for value in [None, {'private':True,'full_name':'fork/project'}, {'private':False,'full_name':'evil/../x'}]:
            github=FakeGitHub();github.metadata['head']['repo']=value
            with self.assertRaises(StaticError): await github.service().fetch(URL)
        github=FakeGitHub();github.metadata['head']['sha']='branch-name'
        with self.assertRaises(StaticError): await github.service().fetch(URL)

    async def test_baseline_failure_is_explicit_not_a_head_failure(self):
        github=FakeGitHub()
        github.override=lambda r: httpx.Response(404) if '/compare/' in r.url.path else None
        result=await github.service().fetch(URL)
        self.assertEqual(result.baseline_sha,None)
        self.assertTrue(result.head_sources)
        self.assertTrue(result.warnings)
        self.assertEqual(result.files[-1].status,'skipped')

    async def test_file_pagination_and_scanning_cap(self):
        github=FakeGitHub();github.metadata['changed_files']=205
        github.files=[{'filename':f'file{i}.py','status':'added'} for i in range(205)]
        github.head={f'file{i}.py':'x = 1\n' for i in range(205)}
        result=await github.service().fetch(URL)
        self.assertEqual(result.files_not_retrieved,5)
        self.assertEqual(len(result.head_sources),20)
        self.assertEqual(len([r for r in github.requests if r.url.path.endswith('/files')]),2)

    async def test_timeout_rate_limit_redirect_and_oversized_response(self):
        for status,expected in [(429,429),(302,502),(500,502),(401,502)]:
            github=FakeGitHub();github.override=lambda r: httpx.Response(status,headers={'Location':'https://untrusted.invalid'})
            with self.assertRaises(StaticError) as error: await github.service().fetch(URL)
            self.assertEqual(error.exception.status_code,expected)
            self.assertEqual(len(github.requests),1)
        github=FakeGitHub()
        def timeout(r): raise httpx.ReadTimeout('private diagnostic',request=r)
        github.override=timeout
        with self.assertRaises(StaticError) as error: await github.service().fetch(URL)
        self.assertEqual(error.exception.status_code,504)
        github=FakeGitHub();github.override=lambda r:httpx.Response(200,content=b'x'*2000001)
        with self.assertRaises(StaticError): await github.service().fetch(URL)

    async def test_request_and_total_source_budgets(self):
        github=FakeGitHub();service=github.service()
        service.requests=120
        with self.assertRaises(StaticError):await service.fetch(URL)
        service=github.service();service.source_bytes=5000000
        result=await service.fetch(URL)
        self.assertFalse(result.head_sources)

    def test_path_validation(self):
        for path in ['/x.py','../x.py','x/../y.py','a//b.py','a\\b.py','a\nb.py','.git/a.py']:
            self.assertFalse(safe_path(path))
        self.assertTrue(safe_path('src/app.py'))

    async def test_case_collisions_and_non_ascii_paths_are_explicitly_excluded(self):
        github=FakeGitHub(); github.metadata['changed_files']=3
        github.files=[{'filename':p,'status':'added'} for p in ['App.py','app.py','caf\u00e9.py']]
        result=await github.service().fetch(URL)
        self.assertFalse(result.head_sources)
        self.assertTrue(all(r.status=='skipped' for r in result.files))

    async def test_directory_symlink_is_not_followed(self):
        github=FakeGitHub();github.files=[{'filename':'link/app.py','status':'modified'}]
        github.head={'link':'elsewhere'};github.modes['link']='120000'
        result=await github.service().fetch(URL)
        self.assertFalse(result.head_sources)
        self.assertIn('non-directory',result.files[0].reason)

    async def test_nested_regular_file_walks_immutable_directory_tree(self):
        github=FakeGitHub();github.files=[{'filename':'src/app.py','status':'added'}]
        github.head={'app.py':'x = 1\n'}
        subtree='f'*40
        def override(r):
            if r.url.path == f'/repos/fork/project/git/trees/{HEAD_TREE}':
                return httpx.Response(200,json={'truncated':False,'tree':[{'path':'src','mode':'040000','type':'tree','sha':subtree}]})
        github.override=override
        result=await github.service().fetch(URL)
        self.assertEqual(result.head_sources,{'src/app.py':'x = 1\n'})

    async def test_truncated_tree_is_not_treated_as_complete(self):
        github=FakeGitHub()
        github.override=lambda r:httpx.Response(200,json={'truncated':True,'tree':[]}) if '/git/trees/' in r.url.path else None
        result=await github.service().fetch(URL)
        self.assertFalse(result.head_sources)
        self.assertEqual(result.files[0].status,'skipped')

    async def test_malformed_json_and_short_file_listing(self):
        github=FakeGitHub();github.override=lambda r:httpx.Response(200,content=b'invalid json')
        with self.assertRaises(StaticError):await github.service().fetch(URL)
        github=FakeGitHub();github.metadata['changed_files']=2
        result=await github.service().fetch(URL)
        self.assertEqual(result.files_not_retrieved,1)
        self.assertTrue(result.warnings)


def scanner_json(**changes):
    data={'version':VERSION,'results':[],'errors':[],'paths':{'scanned':['targets/app.py']}}
    data.update(changes)
    return json.dumps(data).encode()


class AdapterTests(unittest.IsolatedAsyncioTestCase):
    async def test_workspace_cleanup_success_failure_and_cancellation(self):
        observed=[]
        async def run(args,workspace):
            observed.append(workspace)
            self.assertEqual((workspace/'targets'/'app.py').read_text(),'x = 1\n')
            self.assertIn('--metrics=off',args);self.assertIn('--oss-only',args)
            self.assertNotIn('auto',args)
            return scanner_json()
        with patch('static_analyzer.run_scanner',side_effect=run):
            result=await SemgrepAnalyzer().scan({'app.py':'x = 1\n'},HEAD)
        self.assertEqual(result.scanned_files,{'app.py'})
        self.assertFalse(observed[0].exists())
        for error in [StaticError(504,'Synthetic timeout'),asyncio.CancelledError()]:
            async def fail(args,workspace):
                observed.append(workspace);raise error
            with patch('static_analyzer.run_scanner',side_effect=fail):
                with self.assertRaises(type(error)): await SemgrepAnalyzer().scan({'app.py':'x = 1\n'},HEAD)
            self.assertFalse(observed[-1].exists())

    async def test_no_secrets_or_ambient_config_in_environment(self):
        with patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic','DATABASE_URL':'synthetic','HTTPS_PROXY':'synthetic','PYTHONPATH':'synthetic'}):
            env=scanner_environment(Path('/synthetic'))
        self.assertFalse({'OPENAI_API_KEY','DATABASE_URL','HTTPS_PROXY','PYTHONPATH','ANTHROPIC_API_KEY','GEMINI_API_KEY'} & env.keys())
        self.assertEqual(env['SEMGREP_SEND_METRICS'],'off')
        self.assertEqual(env['OTEL_SDK_DISABLED'],'true')

    async def test_analyzer_limits_precede_execution(self):
        for sources in [{'../a.py':'x'}, {'a.py':'x'*250001}, {'A.py':'x','a.py':'y'}, {f'{i}.py':'x' for i in range(21)}]:
            with patch('static_analyzer.run_scanner',new_callable=AsyncMock) as run:
                with self.assertRaises(StaticError): await SemgrepAnalyzer().scan(sources,HEAD)
                run.assert_not_awaited()

    def test_normalized_messages_are_trusted_not_source_interpolation(self):
        finding={'path':'targets/app.py','check_id':'capstone.python.dynamic-eval',
            'start':{'line':1,'col':1},'end':{'line':1,'col':12},'extra':{'message':'private source snippet'}}
        result=SemgrepAnalyzer().normalize(scanner_json(results=[finding,finding]),{'app.py':'eval(value)\n'},HEAD)
        self.assertEqual(len(result.findings),1)
        self.assertEqual(result.findings[0].analysis_revision,HEAD)
        self.assertNotIn('private source',result.findings[0].message)

    def test_malformed_version_and_unexpected_paths_rejected(self):
        for raw in [b'not json',scanner_json(version='wrong'),scanner_json(paths={'scanned':['/etc/passwd']})]:
            with self.assertRaises(StaticError):SemgrepAnalyzer().normalize(raw,{'app.py':'x\n'},HEAD)

    def test_parser_errors_and_result_limit_report_partial(self):
        result=SemgrepAnalyzer().normalize(scanner_json(errors=[{'message':'source data'}]),{'app.py':'x\n'},HEAD)
        self.assertEqual(result.error_files,{'app.py'})
        self.assertNotIn('source data',repr(result))

    async def test_subprocess_timeout_and_output_limits_kill_group(self):
        class Process:
            pid=999999999
            returncode=None
            stdout=AsyncMock();stderr=AsyncMock()
            wait=AsyncMock(return_value=0)
        process=Process()
        process.stdout.read=AsyncMock(side_effect=[b'x'*2000001])
        process.stderr.read=AsyncMock(return_value=b'')
        with patch('static_analyzer.asyncio.create_subprocess_exec',AsyncMock(return_value=process)), patch('static_analyzer.os.killpg') as kill:
            with self.assertRaises(StaticError):await run_scanner([],Path('/synthetic'))
            kill.assert_called_once()
        with patch('static_analyzer.asyncio.create_subprocess_exec',AsyncMock(side_effect=OSError('private diagnostic'))):
            with self.assertRaises(StaticError) as error:await run_scanner([],Path('/synthetic'))
            self.assertNotIn('private diagnostic',error.exception.message)

    async def test_subprocess_wall_clock_timeout_also_kills_group(self):
        class Deadline:
            async def __aenter__(self):raise TimeoutError()
            async def __aexit__(self,*args):return False
        process=AsyncMock();process.pid=999999999;process.wait.return_value=0
        process.stdout.read.return_value=b'';process.stderr.read.return_value=b''
        with patch('static_analyzer.asyncio.create_subprocess_exec',AsyncMock(return_value=process)), \
            patch('static_analyzer.asyncio.timeout',return_value=Deadline()),patch('static_analyzer.os.killpg') as kill:
            with self.assertRaises(StaticError) as error:await run_scanner([],Path('/synthetic'))
            self.assertEqual(error.exception.status_code,504)
            kill.assert_called_once()


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_complete_zero_finding_scan_and_unconfirmed_file_coverage(self):
        for confirmed in [True,False]:
            snapshot=await FakeGitHub().service().fetch(URL)
            source=AsyncMock();source.fetch.return_value=snapshot
            analyzer=AsyncMock(version=VERSION,rules_hash='synthetic',rules_version='synthetic-v1')
            analyzer.scan.return_value=AnalyzerResult(scanned_files={'app.py'} if confirmed else set())
            result=await StaticAnalysisService(source,analyzer).analyze(URL)
            self.assertEqual(result.status,'completed' if confirmed else 'unavailable')
            self.assertEqual(result.findings,[])
            self.assertEqual(result.files[0].status,'analyzed' if confirmed else 'skipped')

    async def test_orchestration_partial_coverage_without_persistence(self):
        snapshot=await FakeGitHub().service().fetch(URL)
        source=AsyncMock();source.fetch.return_value=snapshot
        analyzer=AsyncMock(version=VERSION,rules_hash='synthetic',rules_version='synthetic-v1')
        analyzer.scan.side_effect=[AnalyzerResult(error_files={'app.py'},warnings=['Parse error']),AnalyzerResult(scanned_files={'app.py'})]
        result=await StaticAnalysisService(source,analyzer).analyze(URL)
        self.assertEqual(result.status,'unavailable')
        self.assertEqual(result.files[0].status,'error')
        self.assertEqual(result.baseline_status,'available')

    async def test_guard_rejects_concurrency_and_releases_on_failure(self):
        source=AsyncMock();source.fetch.side_effect=StaticError(502,'Safe failure')
        service=StaticAnalysisService(source,AsyncMock())
        static_guard.acquire()
        try:
            with self.assertRaises(StaticError) as error:await service.analyze(URL)
            self.assertEqual(error.exception.status_code,429)
        finally:static_guard.release()
        with self.assertRaises(StaticError):await service.analyze(URL)
        self.assertFalse(static_guard.locked())

    async def test_endpoint_is_manual_typed_and_sanitized(self):
        from main import app
        from static_persistence_service import get_static_store
        app.dependency_overrides[get_static_store] = lambda: Mock()
        self.addCleanup(app.dependency_overrides.clear)
        service=AsyncMock();service.analyze.side_effect=StaticError(503,'Scanner unavailable.')
        sign_in(self)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            with patch('main.get_static_service',return_value=service):
                self.assertEqual((await client.get('/health')).status_code,200)
                service.analyze.assert_not_awaited()
                self.assertEqual((await client.post('/api/static-analyses',json={'url':'http://evil/'})).status_code,422)
                service.analyze.assert_not_awaited()
                response=await client.post('/api/static-analyses',json={'url':URL})
                self.assertEqual(response.status_code,503)
                self.assertEqual(response.json()['detail'],'Scanner unavailable.')


class RealSemgrepTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_five_language_rules_and_negative_controls(self):
        """Only synthetic strings, no network retrieval, code execution, or AI."""
        sources={
            'app.py':'def run(value):\n    return eval(value)\n',
            'app.js':'function run(value) { return eval(value); }\n',
            'app.ts':'function run(value: string): unknown { return eval(value); }\n',
            'App.java':'class App { Object run() throws Exception { return java.security.MessageDigest.getInstance("MD5"); } }\n',
            'App.cs':'class App { object Run() { return new System.Security.Cryptography.MD5CryptoServiceProvider(); } }\n',
            'clean.py':'def run(value):\n    return value\n',
            'clean.ts':'function run(value: string): string { return value; }\n',
            'Clean.cs':'class Clean { int Run(int value) { return value; } }\n',
        }
        result=await SemgrepAnalyzer().scan(sources,HEAD)
        self.assertEqual(result.error_files,set())
        self.assertEqual(result.scanned_files,set(sources))
        self.assertEqual({f.rule_id for f in result.findings},{
            'capstone.python.dynamic-eval','capstone.javascript.dynamic-eval','capstone.typescript.dynamic-eval',
            'capstone.java.md5','capstone.csharp.md5'})
        self.assertTrue(all(not f.file_path.startswith(('clean','Clean')) for f in result.findings))

    async def test_actual_literal_zero_rules_all_languages(self):
        sources={'a.py':'x = value / 0\n','a.js':'const x = value / 0;\n',
            'a.ts':'const x: number = value / 0;\n',
            'A.java':'class A { int Run(int value) { return value / 0; } }\n',
            'A.cs':'class A { int Run(int value) { return value / 0; } }\n'}
        result=await SemgrepAnalyzer().scan(sources,HEAD)
        self.assertEqual(result.error_files,set())
        self.assertEqual(len(result.findings),5)
        self.assertTrue(all(f.rule_id.endswith('literal-zero-division') for f in result.findings))

    async def test_actual_incomplete_source_is_not_clean_coverage(self):
        result=await SemgrepAnalyzer().scan({'broken.py':'def broken(\n'},HEAD)
        self.assertTrue(result.error_files or 'broken.py' not in result.scanned_files)

    async def test_csharp_modern_syntax_probe_does_not_assume_support(self):
        result=await SemgrepAnalyzer().scan({'Modern.cs':'public record Person(string Name);\n'},HEAD)
        # Probe is explicitly reported in the docs; no promise of general C# version support.
        self.assertTrue(result.scanned_files or result.error_files or result.warnings)
