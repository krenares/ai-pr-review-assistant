"""Recompute sanitized pilot ratios locally; no private artifacts or analyzer imports."""
import argparse
import hashlib
import json
from pathlib import Path
from score_pilot import score

def reproduce(path):
    summary=json.loads(Path(path).read_text())
    if summary.get('artifact_type')!='sanitized_approved_pilot_summary':
        raise ValueError('Expected approved sanitized summary')
    if hashlib.sha256(Path(__file__).with_name('score_pilot.py').read_bytes()).hexdigest()!=summary['scoring_source_sha256']:
        raise ValueError('Scoring source changed; review version before reproduction')
    if set(summary['analyzers'])!={'OpenAI','Anthropic','Gemini','Semgrep'}:
        raise ValueError('Missing or unexpected analyzer')
    output={}
    for analyzer,entry in summary['analyzers'].items():
        if {x['case_id'] for x in entry['scoring_inputs']}!=set(summary['case_ids']):
            raise ValueError('Missing pilot scoring case')
        output[analyzer]=score(entry['scoring_inputs'])
        if output[analyzer]!=entry['results']:
            raise ValueError('Stored pilot metrics do not reproduce')
    return output

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary',type=Path,default=Path(__file__).resolve().parents[1]/'reports/pilot-summary.json')
    args=parser.parse_args()
    print(json.dumps(reproduce(args.summary),indent=2))
