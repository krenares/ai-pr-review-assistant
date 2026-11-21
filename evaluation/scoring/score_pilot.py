"""Offline metrics over explicitly adjudicated, evaluable cases; no execution APIs."""

def ratio(numerator, denominator, formula):
    return dict(value=numerator / denominator if denominator else None,
                numerator=numerator, denominator=denominator, formula=formula,
                status='defined' if denominator else 'undefined_zero_denominator')


def score(cases):
    tp=fp=fn=tp_case=fn_case=tn_case=fp_case=0
    seen=set();excluded=[]
    for case in cases:
        cid=case['case_id']
        if cid in seen:raise ValueError('Duplicate case')
        seen.add(cid)
        expected=case['expected_defect_ids']
        if len(set(expected))!=len(expected):raise ValueError('Duplicate ground-truth defect')
        if not case['evaluable']:
            excluded.append(cid);continue
        findings=case['findings'];ids=[f['finding_id'] for f in findings]
        if len(set(ids))!=len(ids):raise ValueError('Duplicate finding identifier')
        matched=set();unsupported=set()
        for finding in findings:
            verdict=finding['verdict']
            if verdict=='TP':
                targets=finding.get('matched_defect_ids',[])
                if not targets or not set(targets)<=set(expected):raise ValueError('Unverified defect match')
                matched.update(targets)
            elif verdict=='FP':
                cluster=finding.get('unsupported_cluster_id')
                if not isinstance(cluster,str) or not cluster:raise ValueError('FP cluster required')
                unsupported.add(cluster)
            elif verdict=='DUPLICATE':
                original=finding.get('duplicate_of')
                if original not in ids or original==finding['finding_id']:raise ValueError('Invalid duplicate reference')
                target=next(f for f in findings if f['finding_id']==original)
                if target['verdict'] not in ['TP','FP']:raise ValueError('Duplicate must reference an adjudicated primary finding')
            else:raise ValueError('Finding adjudication is not final')
        tp+=len(matched);fn+=len(set(expected)-matched);fp+=len(unsupported)
        if expected:
            if matched:tp_case+=1
            else:fn_case+=1
        elif unsupported:fp_case+=1
        else:tn_case+=1
    return dict(detection_counts=dict(TP=tp,FP=fp,FN=fn),
                clean_case_counts=dict(TN_case=tn_case,FP_flagged_clean_cases=fp_case),
                case_confusion_matrix=dict(TP_case=tp_case,FN_case=fn_case,TN_case=tn_case,FP_case=fp_case),
                excluded_case_ids=excluded,
                metrics=dict(precision=ratio(tp,tp+fp,'TP/(TP+FP)'),
                             recall=ratio(tp,tp+fn,'TP/(TP+FN)'),
                             f1=ratio(2*tp,2*tp+fp+fn,'2TP/(2TP+FP+FN)'),
                             clean_control_false_positive_rate=ratio(fp_case,fp_case+tn_case,'FP_flagged_clean_cases/evaluated_clean_cases'),
                             case_specificity=ratio(tn_case,tn_case+fp_case,'TN_case/(TN_case+FP_flagged_clean_cases)')))
