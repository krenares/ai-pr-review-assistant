"""Reproduce sanitized fresh-benchmark metrics offline with the existing scorer.

No provider, database, harness, dotenv or private-evidence imports. This verifies
derived-report arithmetic/inventory, not the authenticity of private execution.
"""
import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import statistics
import sys

EVALUATION=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(EVALUATION/'scoring'))
from score_pilot import score

PROVIDERS=('OpenAI','Anthropic','Gemini','Semgrep')
CASES={'PY-02','PY-03','JS-01','JS-02','JS-03','TS-01','TS-02','TS-03','JAVA-01','JAVA-02','JAVA-03','CS-01','CS-02','CS-03'}
MISSING={('TS-02','Gemini'),('TS-01','Semgrep'),('TS-02','Semgrep')}

def require(condition,message):
    if not condition:raise ValueError(message)
def stats(values):
    return dict(n=len(values),mean=statistics.mean(values) if values else None,
        median=statistics.median(values) if values else None,
        minimum=min(values) if values else None,maximum=max(values) if values else None)
def metric(rows):
    inputs=[r['scoring_input'] for r in rows]
    return dict(results=score(inputs),coverage=dict(planned=len(rows),
        evaluable=sum(x['evaluable'] for x in inputs),
        evaluable_defect_cases=sum(x['evaluable'] and bool(x['expected_defect_ids']) for x in inputs),
        planned_defect_cases=sum(bool(x['expected_defect_ids']) for x in inputs),
        evaluable_clean_cases=sum(x['evaluable'] and not x['expected_defect_ids'] for x in inputs)))
def reproduce_data(data):
    require(data.get('artifact_type')=='sanitized_project_owner_approved_fresh_benchmark','Wrong report contract')
    require(data.get('independent_expert_validated') is False,'Expert validation misrepresented')
    require(hashlib.sha256((EVALUATION/'scoring/score_pilot.py').read_bytes()).hexdigest()==data['scoring_source_sha256'],'Scorer changed')
    require(len(data['case_ids'])==14 and set(data['case_ids'])==CASES,'Fresh cohort changed')
    require(set(data['case_metadata'])==CASES and data['excluded_development_case']['case_id']=='PY-01','Case metadata changed')
    rows=data['observations'];pairs=[(r['case_id'],r['analyzer']) for r in rows]
    require(len(pairs)==len(set(pairs))==56 and set(pairs)=={(c,p) for c in CASES for p in PROVIDERS},'Missing/duplicate outcome')
    require({(r['case_id'],r['analyzer']) for r in rows if not r['evaluable']}==MISSING,'Unassessed coverage changed')
    require(data['sample']==dict(fresh_cases=14,defective_cases=9,clean_controls=5,planned_analyzer_case_pairs=56,evaluable_analyzer_case_pairs=53),'Sample counts changed')
    for r in rows:
        x=r['scoring_input'];meta=data['case_metadata'][r['case_id']]
        require(x['case_id']==r['case_id'] and x['expected_defect_ids']==meta['expected_defect_ids'] and x['evaluable']==r['evaluable'],'Scoring input drift')
        require(r['language']==meta['language'],'Language stratum changed')
        if not r['evaluable']:
            require(r['classification']=='Unassessed' and r['finding_count'] is None and r['usage'] is None and r['cost'] is None,'Unavailable outcome fabricated')
            require(x['findings']==[],'Excluded scorer encoding changed')
        elif r['classification']=='TP':
            require(len(x['findings'])==r['finding_count']==1 and x['findings'][0]['verdict']=='TP' and x['findings'][0]['matched_defect_ids']==x['expected_defect_ids'],'Approved finding mapping changed')
        elif r['classification'] in ['FN','TN_case']:
            require(x['findings']==[] and r['finding_count']==0 and bool(x['expected_defect_ids'])==(r['classification']=='FN'),'Zero finding classification changed')
        else:raise ValueError('Unsupported adjudication')
    require(set(data['analyzers'])==set(PROVIDERS),'Unexpected analyzer')
    complete=sorted(c for c in CASES if all((c,p) not in MISSING for p in PROVIDERS))
    require(data['common_complete_case_ids']==complete,'Common cohort changed')
    recomputed={}
    timing=[]
    for r in rows:
        if r['saved_monotonic_seconds'] is not None and abs(r['saved_monotonic_seconds']-r['timestamp_span_seconds'])>1:
            timing.append(dict(job_id=r['case_id']+'--'+r['analyzer'],saved_monotonic_seconds=r['saved_monotonic_seconds'],
                timestamp_span_seconds=r['timestamp_span_seconds'],uncertainty='Discrepancy retained; cause unknown. Excluded from uncontested-latency aggregates.'))
    require(timing==data['timing_discrepancies'],'Timing uncertainty changed')
    flagged={x['job_id'] for x in timing}
    for provider in PROVIDERS:
        selected=[r for r in rows if r['analyzer']==provider];entry=data['analyzers'][provider]
        actual=metric(selected);require(actual=={k:entry[k] for k in actual},'Overall metrics/coverage changed')
        for dimension,field in [('per_language','language'),('per_category','frozen_category')]:
            grouped={v:metric([r for r in selected if r[field]==v]) for v in sorted({r[field] for r in selected})}
            require(grouped==entry[dimension],'Stratum metrics changed')
        for name,predicate in [('pilot_only',lambda r:r['phase']=='pilot-1'),('remaining_batches_only',lambda r:r['phase']!='pilot-1'),('common_complete_case_cohort',lambda r:r['case_id'] in complete)]:
            require(metric([r for r in selected if predicate(r)])==entry[name],'Cohort metrics changed')
        quality=[q for r in selected for q in r['findings_quality']]
        for q in quality:
            require(q['severity_exact_match']==(q['reported_severity']==q['frozen_severity']),'Severity comparison changed')
            require(q['category_exact_match']==((q['reported_category']==q['frozen_category']) if q['reported_category'] is not None else None),'Unavailable category fabricated')
        qactual=dict(approved_tp_finding_denominator=len(quality),
            severity_exact_matches=sum(q['severity_exact_match'] for q in quality),
            severity_comparisons=[dict(case_id=r['case_id'],reported=q['reported_severity'],frozen=q['frozen_severity']) for r in selected for q in r['findings_quality']],
            category_exact_matches=sum(q['category_exact_match'] is True for q in quality),
            category_available_comparisons=sum(q['category_exact_match'] is not None for q in quality),
            category_unavailable=sum(q['category_exact_match'] is None for q in quality),
            location_counts=dict(Counter(q['mechanical_location_class'] for q in quality)))
        require(qactual==entry['quality_diagnostics'],'Quality diagnostic arithmetic changed')
        perf=entry['performance']
        costs=[Decimal(str(r['cost']['estimate'])) for r in selected if r['cost'] and r['cost']['status']=='verified_estimate']
        require((str(sum(costs)) if costs else None)==perf['known_usage_based_cost_usd'] and len(costs)==perf['records_with_cost_estimate'],'Known cost subtotal changed')
        require(perf['actual_provider_invoice_known'] is (None if provider=='Semgrep' else False),'Estimated costs mislabeled as invoices')
        require(stats([r['saved_monotonic_seconds'] for r in selected if r['saved_monotonic_seconds'] is not None])==perf['all_recorded_monotonic_seconds'],'Saved latency changed')
        require(stats([r['saved_monotonic_seconds'] for r in selected if r['saved_monotonic_seconds'] is not None and r['case_id']+'--'+provider not in flagged])==perf['uncontested_monotonic_seconds'],'Timing uncertainty ignored')
        for key,stored in perf['token_usage'].items():
            values=[r['usage'][key] for r in selected if r['usage'] and r['usage'].get(key) is not None]
            require(dict(known_sum=sum(values) if values else None,known_records=len(values),planned_records=len(selected))==stored,'Token availability/total changed')
        recomputed[provider]=actual
    total=str(sum(Decimal(data['analyzers'][p]['performance']['known_usage_based_cost_usd']) for p in PROVIDERS if p!='Semgrep'))
    require(total==data['known_ai_cost_estimates_sum_usd'] and data['full_ai_invoice_total_usd'] is None,'Unknown total cost fabricated')
    return recomputed

def reproduce(path):
    return reproduce_data(json.loads(Path(path).read_text()))
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary',type=Path,default=Path(__file__).with_name('fresh-benchmark-results.json'))
    args=parser.parse_args()
    result=reproduce(args.summary)
    print(json.dumps(dict(validation='passed',analyzers=result,network=False,private_evidence_required=False),indent=2))
