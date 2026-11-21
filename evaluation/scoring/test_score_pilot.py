import unittest
from score_pilot import score

def case(cid='positive',expected=('D1',),findings=(),evaluable=True):
    return dict(case_id=cid,expected_defect_ids=list(expected),findings=list(findings),evaluable=evaluable)
def tp(fid='f',defect='D1'):
    return dict(finding_id=fid,verdict='TP',matched_defect_ids=[defect])
def fp(fid='wrong',cluster='unsupported-1'):
    return dict(finding_id=fid,verdict='FP',unsupported_cluster_id=cluster)

class ScoringTests(unittest.TestCase):
    def test_approved_positive_and_zero_control(self):
        r=score([case(findings=[tp()]),case('control',expected=[])])
        self.assertEqual(r['detection_counts'],dict(TP=1,FP=0,FN=0))
        self.assertEqual(r['clean_case_counts'],dict(TN_case=1,FP_flagged_clean_cases=0))
        self.assertEqual([r['metrics'][k]['value'] for k in ['precision','recall','f1','case_specificity']],[1,1,1,1])
        self.assertEqual(r['metrics']['clean_control_false_positive_rate']['value'],0)
    def test_no_detection_is_false_negative(self):
        r=score([case()]);self.assertEqual(r['detection_counts'],dict(TP=0,FP=0,FN=1))
        self.assertEqual(r['metrics']['recall']['value'],0)
        self.assertIsNone(r['metrics']['precision']['value'])
        self.assertEqual(r['metrics']['f1']['value'],0)
    def test_wrong_alert_on_defective_case_is_fp_and_fn(self):
        r=score([case(findings=[fp()])]);self.assertEqual(r['detection_counts'],dict(TP=0,FP=1,FN=1))
        self.assertEqual(r['case_confusion_matrix']['FN_case'],1)
        self.assertEqual(r['clean_case_counts']['FP_flagged_clean_cases'],0)
    def test_extra_alert_does_not_erase_tp(self):
        r=score([case(findings=[tp(),fp()])]);self.assertEqual(r['detection_counts'],dict(TP=1,FP=1,FN=0))
        self.assertEqual(r['metrics']['precision']['value'],0.5)
        self.assertAlmostEqual(r['metrics']['f1']['value'],2/3)
    def test_clean_case_with_multiple_unsupported_findings(self):
        r=score([case('control',[],[fp('a','x'),fp('b','y')])])
        self.assertEqual(r['detection_counts']['FP'],2)
        self.assertEqual(r['clean_case_counts'],dict(TN_case=0,FP_flagged_clean_cases=1))
        self.assertEqual(r['metrics']['case_specificity']['value'],0)
        self.assertEqual(r['metrics']['clean_control_false_positive_rate']['value'],1)
    def test_duplicate_reference_defect_not_double_counted(self):
        r=score([case(findings=[tp('a'),tp('b')])]);self.assertEqual(r['detection_counts']['TP'],1)
    def test_duplicate_unsupported_cluster_not_double_counted(self):
        r=score([case(findings=[fp('a','x'),fp('b','x')])]);self.assertEqual(r['detection_counts']['FP'],1)
    def test_explicit_duplicate(self):
        r=score([case(findings=[tp('a'),dict(finding_id='b',verdict='DUPLICATE',duplicate_of='a')])])
        self.assertEqual(r['detection_counts']['TP'],1)
    def test_incomplete_run_is_neither_fn_nor_tn(self):
        r=score([case(evaluable=False),case('control',[],evaluable=False)])
        self.assertEqual(r['detection_counts'],dict(TP=0,FP=0,FN=0))
        self.assertEqual(r['clean_case_counts']['TN_case'],0);self.assertEqual(len(r['excluded_case_ids']),2)
    def test_undefined_denominators(self):
        r=score([])
        self.assertTrue(all(m['value'] is None and m['status']=='undefined_zero_denominator' for m in r['metrics'].values()))
    def test_no_defect_control_only_recall_undefined(self):
        r=score([case('control',[])])
        self.assertIsNone(r['metrics']['recall']['value']);self.assertIsNone(r['metrics']['f1']['value'])
        self.assertEqual(r['metrics']['case_specificity']['value'],1)
    def test_unknown_defect_rejected(self):
        with self.assertRaises(ValueError):score([case(findings=[tp(defect='not-frozen')])])
    def test_pending_finding_rejected(self):
        with self.assertRaises(ValueError):score([case(findings=[dict(finding_id='a',verdict='pending')])])
    def test_duplicate_case_rejected(self):
        with self.assertRaises(ValueError):score([case(),case()])
    def test_duplicate_finding_id_rejected(self):
        with self.assertRaises(ValueError):score([case(findings=[tp(),tp()])])
    def test_missing_or_duplicate_expected_jobs(self):
        from validate_evidence import exact_job_inventory
        wanted={(c,a) for c in ['PY-02','TS-03'] for a in ['OpenAI','Anthropic','Gemini','Semgrep']}
        self.assertEqual(exact_job_inventory(list(wanted),wanted),wanted)
        with self.assertRaises(ValueError):exact_job_inventory(list(wanted)[:-1],wanted)
        with self.assertRaises(ValueError):exact_job_inventory(list(wanted)+[next(iter(wanted))],wanted)

if __name__=='__main__':unittest.main()
