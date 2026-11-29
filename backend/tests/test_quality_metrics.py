"""Pure evidence metrics and mocked endpoints; no live data or analyzers."""
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from pydantic import ValidationError
import main
from comparison_schemas import ComparisonQuery
from quality_service import QualityAssessmentService
from quality_metrics import change_metrics, quality_metrics
from test_review_persistence import pull_request
from test_review_comparison import seed
from test_quality_assessment import seed_static
from test_static_persistence import storage
from github_service import GitHubPullRequest
from auth_support import sign_in
from auth_support import OWNER, Owned, seed_user

class ChangeMetricTests(unittest.TestCase):
    def test_metadata_totals_survive_missing_truncated_and_omitted_patches(self):
        pr=pull_request().model_copy(deep=True)
        pr.additions=300;pr.deletions=200;pr.changed_files=10
        pr.files=pr.files[:1];pr.files[0].patch_status='truncated';pr.files_omitted=9
        m=change_metrics(pr=pr)
        self.assertEqual((m.changed_files,m.additions,m.deletions,m.changed_lines),(10,300,200,500))
        self.assertEqual(m.patch_coverage,'incomplete')
        self.assertEqual(m.source,'github_pr_metadata')

    def test_complete_patch_and_zero_change(self):
        pr=pull_request().model_copy(deep=True);pr.changed_files=1;pr.files=pr.files[:1]
        self.assertEqual(change_metrics(pr=pr).patch_coverage,'complete')
        pr.changed_files=pr.additions=pr.deletions=0;pr.files=[]
        self.assertEqual(change_metrics(pr=pr).changed_lines,0)

    def test_missing_snapshot_is_null_not_zero(self):
        m=change_metrics();self.assertIsNone(m.changed_files);self.assertIsNone(m.changed_lines)
        self.assertEqual(m.source,'not_stored')

    def test_upstream_missing_totals_not_defaulted_to_zero(self):
        metadata={'number':1,'title':'Synthetic','body':None,'user':None,'state':'open',
            'head':{'ref':'feature'},'base':{'ref':'main','repo':{'private':False}},
            'changed_files':1,'additions':2,'deletions':1}
        GitHubPullRequest.model_validate(metadata)
        for key in ['changed_files','additions','deletions']:
            missing=dict(metadata);missing.pop(key)
            with self.assertRaises(ValidationError):GitHubPullRequest.model_validate(missing)

class SavedMetricTests(unittest.TestCase):
    def setUp(self):
        self.engine,_=storage(self);self.service=Owned(QualityAssessmentService())
        self.query=ComparisonQuery(repository='example/project',pr_number=1)
    def result(self):return self.service.assess(self.query).quality_metrics

    def test_empty_missing_sources_remain_unknown(self):
        m=self.result();self.assertEqual(m.review_priority,'unknown')
        self.assertEqual(len(m.missing_sources),5)
        self.assertTrue(all(s.finding_reports is None for s in m.sources))

    def test_saved_zero_is_distinct_from_missing_and_incomplete(self):
        seed(self.engine,files=[('app.py',True)])
        m=self.result();self.assertEqual(m.sources[0].finding_reports,0)
        self.assertIsNone(m.sources[1].finding_reports)
        self.assertEqual(m.review_priority,'unknown')
        self.assertEqual(m.sources[0].coverage,'reported_scope')

    def test_all_zero_with_reported_scope_is_not_safety(self):
        for i,p in enumerate(['OpenAI','Anthropic','Gemini'],1):seed(self.engine,identifier=i,provider=p,files=[('app.py',True)])
        seed_static(self.engine,findings=False)
        m=self.result();self.assertEqual(m.review_priority,'no_reported_findings')
        self.assertIn('never safety',m.methodology)

    def test_partial_and_unknown_ai_coverage_are_flagged(self):
        seed(self.engine,partial=True)
        seed(self.engine,identifier=2,provider='Anthropic')
        m=self.result();self.assertEqual(m.sources[0].coverage,'incomplete')
        self.assertEqual(m.sources[1].coverage,'unknown')
        self.assertEqual(m.limited_sources,['OpenAI','Anthropic'])

    def test_raw_duplicates_preserve_counts_without_inflating_priority(self):
        seed(self.engine,findings=['Medium','Medium','Low'])
        m=self.result();self.assertEqual(m.review_priority,'Medium')
        self.assertEqual(m.sources[0].finding_reports,3)
        self.assertEqual(m.sources[0].by_severity['Medium'],2)
        self.assertEqual(sum(m.sources[0].by_category.values()),3)

    def test_baseline_never_raises_current_priority_and_static_category_unknown(self):
        seed_static(self.engine)
        result=self.service.assess(self.query)
        scan=result.static_analysis.scan
        for f in scan.findings:f.normalized_severity='High' if f.revision_side=='baseline' else 'Low'
        m=quality_metrics(result.ai,scan)
        self.assertEqual(m.review_priority,'Low')
        self.assertEqual([s.finding_reports for s in m.sources[-2:]],[1,1])
        self.assertIsNone(m.sources[-1].by_category)
        self.assertEqual(m.sources[-1].by_severity['High'],1)

    def test_static_snapshot_churn_unknown_not_reconstructed_from_ai_coverage(self):
        seed_static(self.engine,findings=False)
        m=self.result();self.assertEqual(m.change.source,'saved_static_snapshot')
        self.assertIsNotNone(m.change.changed_files);self.assertIsNotNone(m.change.revision)
        self.assertIsNone(m.change.additions);self.assertIsNone(m.change.changed_lines)

    def test_static_coverage_warnings_errors_and_unknown_severity(self):
        seed_static(self.engine)
        r=self.service.assess(self.query);scan=r.static_analysis.scan
        scan.warnings=['Synthetic coverage warning']
        for f in scan.findings:f.normalized_severity=None
        m=quality_metrics(r.ai,scan)
        self.assertEqual(m.sources[3].coverage,'incomplete')
        self.assertEqual(m.sources[3].by_severity['Unknown'],1)
        self.assertEqual(m.review_priority,'unknown')

class MetricEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_adds_metrics_without_changing_existing_fields(self):
        pr=pull_request()
        with patch('main.GitHubService.fetch',new_callable=AsyncMock,return_value=pr),patch('main.Settings.from_environment'):
            sign_in(self)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
                r=await client.post('/api/pull-requests/fetch?include_metrics=true',json={'url':'https://github.com/example/project/pull/42'})
        self.assertEqual(r.status_code,200)
        data=r.json();metrics=data.pop('change_metrics')
        self.assertEqual(data,pr.model_dump());self.assertEqual(metrics['changed_lines'],3)
