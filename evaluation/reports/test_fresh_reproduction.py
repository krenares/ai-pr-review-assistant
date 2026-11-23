"""Regression checks for sanitized reproduction, using the existing scorer."""
import copy,json,socket,unittest
from pathlib import Path
from unittest.mock import patch
from reproduce_fresh_benchmark import reproduce_data
class FreshReproductionTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads(Path(__file__).with_name('fresh-benchmark-results.json').read_text())
    def rejected(self,mutate):
        data=copy.deepcopy(self.data);mutate(data)
        with self.assertRaises(ValueError):reproduce_data(data)
    def test_saved_report_reproduces_without_network(self):
        with patch.object(socket.socket,'connect',side_effect=AssertionError('No network')):
            actual=reproduce_data(self.data)
        self.assertEqual(actual['Semgrep']['results']['detection_counts'],dict(TP=3,FP=0,FN=4))
        self.assertEqual(actual['Gemini']['coverage']['evaluable'],13)
    def test_changed_metrics_rejected(self):
        self.rejected(lambda d:d['analyzers']['OpenAI']['results']['detection_counts'].update(TP=8))
    def test_missing_pair_rejected(self):
        self.rejected(lambda d:d['observations'].pop())
    def test_unassessed_not_encoded_as_clean_result(self):
        def mutate(d):
            r=next(x for x in d['observations'] if x['case_id']=='TS-02' and x['analyzer']=='Gemini')
            r.update(finding_count=0,classification='FN')
        self.rejected(mutate)
    def test_changed_scorer_rejected(self):
        self.rejected(lambda d:d.update(scoring_source_sha256='0'*64))
    def test_unknown_invoice_not_zero(self):
        self.rejected(lambda d:d.update(full_ai_invoice_total_usd='0'))
    def test_partial_and_timing_qualifications_retained(self):
        for p in ['OpenAI','Anthropic']:
            r=next(x for x in self.data['observations'] if x['case_id']=='JAVA-02' and x['analyzer']==p)
            self.assertEqual(r['saved_status'],'partial')
            self.assertTrue(r['original_warnings'])
            self.assertEqual(r['findings_quality'][0]['mechanical_location_class'],'unavailable')
        anomaly=next(x for x in self.data['timing_discrepancies'] if x['job_id']=='CS-01--Gemini')
        self.assertGreater(anomaly['timestamp_span_seconds'],60)
        self.assertLess(anomaly['saved_monotonic_seconds'],30)
    def test_timing_exclusion_cannot_be_silently_removed(self):
        self.rejected(lambda d:d.update(timing_discrepancies=[]))
if __name__=='__main__':unittest.main()
