import json,unittest
from decimal import Decimal
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class PlanTests(unittest.TestCase):
    def setUp(self):
        self.plan=json.loads((ROOT/'reports/remaining-benchmark-plan.json').read_text())
        self.cases=json.loads((ROOT/'cases.json').read_text())['cases']
    def test_exact_remaining_cases_and_revisions(self):
        expected={c['case_id']:c for c in self.cases if c['case_id'] not in ['PY-01','PY-02','TS-03']}
        self.assertEqual(set(self.plan['remaining_case_ids']),set(expected))
        self.assertEqual(len(expected),12)
        for entry in self.plan['cases']:
            original=expected[entry['case_id']]
            self.assertEqual(entry['pr_number'],original['publication']['pr_number'])
            self.assertEqual(entry['head_sha'],original['immutable_head_sha'])
            self.assertEqual(entry['base_sha'],original['immutable_baseline_sha'])
            self.assertEqual(entry['canonical_diff_sha256'],original['fixtures']['diff_sha256'])
    def test_batches_partition_and_request_caps(self):
        plan=self.plan;ids=[c for b in plan['batches'] for c in b['case_ids']]
        self.assertEqual(len(ids),len(set(ids)));self.assertEqual(set(ids),set(plan['remaining_case_ids']))
        for key,total in [('maximum_provider_requests',36),('maximum_static_jobs',12),('maximum_head_baseline_scans',24)]:
            self.assertEqual(sum(b[key] for b in plan['batches']),total)
    def test_cost_scenario_not_authorization(self):
        p=self.plan;rates=p['pricing_scenario']['maximum_input_output_usd_per_million']
        per_case=sum((20000*Decimal(i)+3000*Decimal(o))/1000000 for i,o in rates.values())
        self.assertEqual(per_case*12,Decimal(p['conditional_total_reservations_usd']))
        for b in p['batches']:
            self.assertEqual(per_case*len(b['case_ids']),Decimal(b['conditional_conservative_reservations_usd']))
            self.assertLessEqual(per_case*len(b['case_ids']),Decimal(b['proposed_reservation_ceiling_usd']))
        self.assertFalse(p['execution_authorized']);self.assertIsNone(p['future_metrics'])
        self.assertIsNone(p['pricing_scenario']['actual_future_cost'])
        self.assertEqual(p['safety']['automatic_retries'],0)
    def test_language_and_reference_balance(self):
        rows=self.plan['cases'];self.assertEqual(len({r['language'] for r in rows}),5)
        self.assertEqual(sum(r['reference_classification']=='defect' for r in rows),8)
        self.assertEqual(sum(r['reference_classification']=='clean_control' for r in rows),4)
