"""Isolated database transactions and offline migrations; never use real credentials."""

from datetime import datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import database
import main
from models import Base, Review
from review_persistence_service import ReviewPersistenceService
from static_analyzer import VERSION
from static_models import StaticAnalysisRun, StaticAnalyzedFile, StaticFindingRecord
from static_persistence_service import StaticPersistenceService, get_static_store
from static_repository import StaticAnalysisRepository
from static_schemas import StaticAnalysisResponse, StaticFileCoverage, StaticFinding
from auth_support import sign_in
from auth_support import OWNER, Owned, seed_user

URL = 'https://github.com/example/synthetic/pull/1'
HEAD, BASE = 'a'*40, 'b'*40
TIME = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)


def scan_result(*, findings=True, baseline=True, timing=True):
    def finding(revision):
        return StaticFinding(file_path='app.py', rule_id='capstone.python.dynamic-eval',
            severity='High', original_severity='WARNING', message='Synthetic static finding.',
            start_line=1, end_line=1, start_column=1, end_column=8,
            analysis_revision=revision, coverage_status='complete_file')
    return StaticAnalysisResponse(repository='example/synthetic', pr_number=1, head_repository='fork/synthetic',
        head_sha=HEAD, base_sha=BASE, baseline_sha=BASE if baseline else None,
        baseline_status='available' if baseline else 'unavailable', engine_version=VERSION,
        rules_version='synthetic-v1', rules_sha256='c'*64, status='completed' if baseline else 'partial',
        duration_ms=6405 if timing else None, started_at=TIME if timing else None, completed_at=TIME if timing else None,
        changed_files=1, files_not_retrieved=0,
        files=[StaticFileCoverage(file_path='app.py', change_status='modified', language='Python', revision_side='head',
            analysis_revision=HEAD, status='analyzed', content_sha256='d'*64),
            StaticFileCoverage(file_path='app.py', change_status='modified', language='Python', revision_side='baseline',
                analysis_revision=BASE if baseline else None, status='analyzed' if baseline else 'skipped',
                reason=None if baseline else 'Baseline unavailable.')],
        findings=[finding(HEAD)] if findings else [], baseline_findings=[finding(BASE)] if findings and baseline else [],
        warnings=[] if baseline else ['Comparison baseline unavailable.'])


def storage(test):
    engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread':False})
    @event.listens_for(engine, 'connect')
    def foreign_keys(connection, _):connection.execute('PRAGMA foreign_keys=ON')
    Base.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)'))
        connection.execute(text("INSERT INTO alembic_version VALUES ('0006_require_ownership')"))
    seed_user(engine)
    test.addCleanup(engine.dispose)
    for target in ('database.get_engine',):
        mocked=patch(target,return_value=engine);mocked.start();test.addCleanup(mocked.stop)
    for target in ('static_persistence_service.verify_database_target','review_persistence_service.verify_database_target'):
        mocked=patch(target);mocked.start();test.addCleanup(mocked.stop)
    return engine, Owned(StaticPersistenceService())


class StaticStorageTests(unittest.TestCase):
    def setUp(self):self.engine,self.store=storage(self)

    def count(self,model):
        with Session(self.engine) as session:return session.scalar(select(func.count()).select_from(model))

    def test_round_trip_preserves_identity_revisions_locations_and_original_severity(self):
        self.store.check_ready()
        scan_id=self.store.save(URL,scan_result())
        saved=self.store.get(scan_id)
        self.assertEqual(saved.id,scan_id)
        self.assertEqual((saved.head_sha,saved.baseline_sha),(HEAD,BASE))
        self.assertEqual(saved.duration_ms,6405)
        self.assertEqual(saved.started_at,TIME)
        self.assertIsNotNone(saved.created_at.tzinfo)
        self.assertEqual([f.revision_side for f in saved.findings],['head','baseline'])
        self.assertEqual(saved.findings[0].original_severity,'WARNING')
        self.assertEqual(saved.findings[0].normalized_severity,'High')
        self.assertEqual(saved.findings[0].start_column,1)
        self.assertEqual(saved.files[0].content_sha256,'d'*64)
        self.assertEqual(saved.head_repository,'fork/synthetic')
        self.assertEqual(saved.disclaimer,scan_result().disclaimer)

    def test_completed_zero_findings_run_is_saved(self):
        scan_id=self.store.save(URL,scan_result(findings=False))
        self.assertEqual(self.store.get(scan_id).findings,[])
        self.assertEqual(self.count(StaticAnalysisRun),1)
        self.assertEqual(self.store.list().items[0].finding_count,0)
        self.assertEqual(self.store.list().items[0].baseline_finding_count,0)

    def test_partial_coverage_and_unknown_metadata_remain_null(self):
        result=scan_result(baseline=False,timing=False)
        result.findings[0].original_severity=None
        saved=self.store.get(self.store.save(URL,result))
        self.assertEqual(saved.status,'partial')
        self.assertIsNone(saved.duration_ms)
        self.assertIsNone(saved.started_at)
        self.assertIsNone(saved.baseline_sha)
        self.assertIsNone(saved.findings[0].original_severity)
        self.assertIsNone(saved.files[1].analysis_revision)
        self.assertEqual(saved.files[1].reason,'Baseline unavailable.')
        self.assertEqual(saved.warnings,['Comparison baseline unavailable.'])

    def test_skipped_long_paths_and_redacted_duplicates_are_not_truncated_or_discarded(self):
        result=scan_result(findings=False)
        for path in ['x'*600+'.py','[excluded-path]','[excluded-path]']:
            result.files.append(StaticFileCoverage(file_path=path, change_status='modified', language='Python',
                revision_side='head', analysis_revision=HEAD,status='skipped',reason='Excluded by retrieval policy.'))
        result.status='partial'
        saved=self.store.get(self.store.save(URL,result))
        self.assertEqual(len(saved.files),5)
        self.assertTrue(any(len(f.file_path)>512 for f in saved.files))

    def test_failure_after_parent_flush_rolls_back_all_tables(self):
        original=StaticAnalysisRepository.add
        def fail(repo,run):
            original(repo,run)
            raise OperationalError('private SQL diagnostic',{},Exception('private DSN diagnostic'))
        with patch.object(StaticAnalysisRepository,'add',fail):
            with self.assertRaises(database.DatabaseError) as error:self.store.save(URL,scan_result())
        self.assertNotIn('private',str(error.exception))
        for model in (StaticAnalysisRun,StaticFindingRecord,StaticAnalyzedFile):self.assertEqual(self.count(model),0)
        self.store.save(URL,scan_result(findings=False))
        self.assertEqual(self.count(StaticAnalysisRun),1)

    def test_commit_failure_rolls_back_children_and_parent(self):
        with patch.object(Session,'commit',side_effect=OperationalError('private',{},Exception('private'))):
            with self.assertRaises(database.DatabaseError):self.store.save(URL,scan_result())
        for model in (StaticAnalysisRun,StaticFindingRecord,StaticAnalyzedFile):self.assertEqual(self.count(model),0)

    def test_child_constraint_failure_is_atomic(self):
        result=scan_result();result.findings[0].message=' '
        with self.assertRaises(database.DatabaseError):self.store.save(URL,result)
        for model in (StaticAnalysisRun,StaticFindingRecord,StaticAnalyzedFile):self.assertEqual(self.count(model),0)

    def test_unexpected_exception_after_flush_also_rolls_back(self):
        original=StaticAnalysisRepository.add
        def fail(repo,run):original(repo,run);raise RuntimeError('Synthetic application failure')
        with patch.object(StaticAnalysisRepository,'add',fail):
            with self.assertRaises(RuntimeError):self.store.save(URL,scan_result())
        self.assertEqual(self.count(StaticAnalysisRun),0)

    def test_identity_and_revision_mismatches_rejected_without_writes(self):
        cases=[]
        result=scan_result();result.repository='other/repository';cases.append(result)
        result=scan_result();result.findings[0].analysis_revision=BASE;cases.append(result)
        result=scan_result();result.files[0].analysis_revision=BASE;cases.append(result)
        result=scan_result();result.head_sha='branch';cases.append(result)
        result=scan_result();result.baseline_sha=None;cases.append(result)
        for result in cases:
            with self.assertRaises(database.DatabaseError):self.store.save(URL,result)
        self.assertEqual(self.count(StaticAnalysisRun),0)

    def test_history_pagination_tiebreak_and_separate_revision_counts(self):
        ids=[self.store.save(URL,scan_result(findings=i!=0)) for i in range(3)]
        with Session(self.engine) as session:
            for run_id in ids:session.get(StaticAnalysisRun,run_id).created_at=TIME
            session.commit()
        expected=sorted(ids,reverse=True)
        first=self.store.list(limit=2);second=self.store.list(limit=2,offset=2)
        self.assertEqual([r.id for r in first.items+second.items],expected)
        self.assertEqual(first.total,3)
        self.assertEqual(sum(r.finding_count for r in first.items+second.items),2)
        self.assertEqual(sum(r.baseline_finding_count for r in first.items+second.items),2)
        self.assertEqual(self.store.list(offset=100).items,[])
        self.assertIsNone(self.store.get(uuid4()))
        for kwargs in ({'limit':0},{'limit':101},{'offset':-1},{'offset':100001}):
            with self.assertRaises(ValueError):self.store.list(**kwargs)

    def test_database_cascade_and_orphan_foreign_key(self):
        run_id=self.store.save(URL,scan_result())
        with self.engine.begin() as connection:
            connection.execute(StaticAnalysisRun.__table__.delete().where(StaticAnalysisRun.id==run_id))
        self.assertEqual(self.count(StaticFindingRecord),0)
        self.assertEqual(self.count(StaticAnalyzedFile),0)
        with Session(self.engine) as session:
            session.add(StaticAnalyzedFile(run_id=uuid4(),file_path='app.py',change_status='added',revision_side='head',status='skipped'))
            with self.assertRaises(IntegrityError):session.flush()

    def test_static_readiness_requires_new_revision_and_actual_tables(self):
        self.store.check_ready()
        for version in ['0001_initial_schema','0002_anthropic_provider','unknown']:
            with self.engine.begin() as connection:connection.execute(text('UPDATE alembic_version SET version_num=:v'),{'v':version})
            with self.assertRaises(database.DatabaseError):self.store.check_ready()

    def test_ai_readiness_accepts_additive_revision_and_ai_records_untouched(self):
        for provider in ('OpenAI','Anthropic','Gemini'):ReviewPersistenceService().check_ready(provider)
        with Session(self.engine) as session:
            review=Review(user_id=OWNER,pr_url=URL,repository_owner='example',repository_name='synthetic',pr_number=1,
                provider='OpenAI',model_identifier='synthetic',summary='Original AI summary',status='completed')
            session.add(review);session.commit();review_id=review.id
        self.store.save(URL,scan_result())
        with Session(self.engine) as session:self.assertEqual(session.get(Review,review_id).summary,'Original AI summary')
        self.assertEqual(self.count(Review),1)

    def test_repository_flushes_but_does_not_commit(self):
        with patch.object(Session,'commit',side_effect=AssertionError('Repository must not commit')):
            with Session(self.engine) as session:
                run=StaticAnalysisRun(user_id=OWNER,pr_url=URL,repository_owner='example',repository_name='synthetic',pr_number=1,
                    head_repository='fork/synthetic',head_sha=HEAD,base_sha=BASE,baseline_status='unavailable',
                    engine='Semgrep CE',engine_version=VERSION,rules_version='synthetic',rules_sha256='c'*64,
                    status='completed',changed_files=0,files_not_retrieved=0,warnings=[],disclaimer='Synthetic')
                StaticAnalysisRepository(session).add(run)
                self.assertIsNotNone(run.id)
        self.assertEqual(self.count(StaticAnalysisRun),0)


class StaticMigrationTests(unittest.TestCase):
    def test_postgresql_offline_sql_is_additive_and_credential_free(self):
        output=StringIO();config=Config(str(Path(__file__).parents[1]/'alembic.ini'),output_buffer=output)
        with patch('database.get_engine',side_effect=AssertionError('No live database access')):
            command.upgrade(config,'0002_anthropic_provider:0003_static_analysis',sql=True)
        sql=output.getvalue()
        for name in ('static_analysis_runs','static_findings','static_analyzed_files'):self.assertIn('CREATE TABLE '+name,sql)
        self.assertEqual(sql.count('CREATE TABLE'),3)
        self.assertEqual(sql.count('ON DELETE CASCADE'),2)
        for forbidden in ('ALTER TABLE reviews','DELETE FROM reviews','DROP TABLE','postgresql://'):self.assertNotIn(forbidden,sql)

    def test_generated_migration_executes_on_disposable_database_and_matches_models(self):
        engine=create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        path=Path(__file__).parents[1]/'alembic/versions/0003_static_analysis.py'
        spec=spec_from_file_location('static_migration',path);module=module_from_spec(spec);spec.loader.exec_module(module)
        with engine.begin() as connection:
            context=MigrationContext.configure(connection)
            with Operations.context(context):module.upgrade()
            inspector=inspect(connection)
            self.assertEqual(set(inspector.get_table_names()),{'static_analysis_runs','static_findings','static_analyzed_files'})
            for model in (StaticAnalysisRun,StaticFindingRecord,StaticAnalyzedFile):
                # Ownership is added later by 0005_auth_and_ownership (covered in test_auth_migrations).
                self.assertEqual({c['name'] for c in inspector.get_columns(model.__tablename__)},set(model.__table__.columns.keys())-{'user_id'})
            self.assertEqual(inspector.get_foreign_keys('static_findings')[0]['options']['ondelete'],'CASCADE')
            self.assertEqual(len(inspector.get_indexes('static_analysis_runs')),2)
            with Operations.context(context):module.downgrade()
            self.assertEqual(inspect(connection).get_table_names(),[])


class StaticHistoryAPITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.engine,self.store=storage(self)
        main.app.dependency_overrides[get_static_store]=lambda:self.store
        self.addCleanup(main.app.dependency_overrides.clear)

    async def test_post_persists_stable_id_and_get_does_not_rescan(self):
        analyzer=AsyncMock();analyzer.analyze.return_value=scan_result(findings=False)
        sign_in(self)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
            with patch('main.get_static_service',return_value=analyzer):
                response=await client.post('/api/static-analyses',json={'url':URL})
                self.assertEqual(response.status_code,200)
                scan_id=response.json()['scan_id'];self.assertEqual(str(UUID(scan_id)),scan_id)
                self.assertEqual(response.headers['location'],f'/api/static-analyses/{scan_id}')
                detail=await client.get(response.headers['location'])
                page=await client.get('/api/static-analyses?limit=1&offset=0')
                self.assertEqual(detail.status_code,200);self.assertEqual(detail.json()['findings'],[])
                self.assertEqual(page.json()['total'],1)
                self.assertEqual(page.json()['items'][0]['finding_count'],0)
                analyzer.analyze.assert_awaited_once()

    async def test_pending_migration_stops_before_github_or_scanner(self):
        with self.engine.begin() as connection:connection.execute(text("UPDATE alembic_version SET version_num='0002_anthropic_provider'"))
        sign_in(self)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
            with patch('main.get_static_service',side_effect=AssertionError('Must not start scan')):
                response=await client.post('/api/static-analyses',json={'url':URL})
                self.assertEqual(response.status_code,503)
                self.assertIn('No static scan was started',response.json()['detail'])

    async def test_storage_failure_after_scan_is_safe_and_does_not_retry(self):
        analyzer=AsyncMock();analyzer.analyze.return_value=scan_result()
        sign_in(self)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
            with patch('main.get_static_service',return_value=analyzer),patch.object(self.store,'save',side_effect=database.DatabaseError('private database details')):
                response=await client.post('/api/static-analyses',json={'url':URL})
                self.assertEqual(response.status_code,503)
                self.assertNotIn('private',response.text)
                self.assertIn('completed but could not be saved',response.json()['detail'])
                analyzer.analyze.assert_awaited_once()
        self.assertEqual(self.store.list().total,0)

    async def test_empty_pagination_validation_missing_id_and_safe_errors(self):
        sign_in(self)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
            self.assertEqual((await client.get('/api/static-analyses')).json()['items'],[])
            self.assertEqual((await client.get('/api/static-analyses/'+str(uuid4()))).status_code,404)
            self.assertEqual((await client.get('/api/static-analyses/not-a-uuid')).status_code,422)
            for query in ('limit=0','limit=101','offset=-1','offset=100001'):
                self.assertEqual((await client.get('/api/static-analyses?'+query)).status_code,422)
            for method,url in [('list','/api/static-analyses'),('get','/api/static-analyses/'+str(uuid4()))]:
                with patch.object(self.store,method,side_effect=database.DatabaseError('private details')):
                    response=await client.get(url)
                    self.assertEqual(response.status_code,503);self.assertNotIn('private',response.text)

    async def test_readonly_history_queries_do_not_write_or_trigger_analysis(self):
        scan_id=self.store.save(URL,scan_result())
        statements=[]
        @event.listens_for(self.engine,'before_cursor_execute')
        def capture(_,__,statement,*args):statements.append(statement)
        sign_in(self)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
            with patch('main.get_static_service',side_effect=AssertionError('No analysis allowed')):
                self.assertEqual((await client.get('/api/static-analyses')).status_code,200)
                self.assertEqual((await client.get('/api/static-analyses/'+str(scan_id))).status_code,200)
        self.assertTrue(statements)
        self.assertTrue(all(s.lstrip().upper().startswith('SELECT') for s in statements))
