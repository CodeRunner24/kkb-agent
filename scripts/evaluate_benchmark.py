"""Score structured answers, missing cases, provenance and latency, without an LLM judge."""
import argparse
import json
import math
import statistics
import hashlib
from pathlib import Path

def compare(expected, actual, abs_tol=0.01, rel_tol=1e-9):
    if isinstance(expected, bool) or expected is None:
        return type(expected) is type(actual) and expected == actual
    if isinstance(expected, (int,float)):
        return (isinstance(actual,(int,float)) and not isinstance(actual,bool) and math.isfinite(actual)
                and (expected == actual if isinstance(expected,int) else math.isclose(expected, actual, abs_tol=abs_tol, rel_tol=rel_tol)))
    if isinstance(expected, dict):
        return isinstance(actual,dict) and expected.keys()==actual.keys() and all(compare(v,actual[k],abs_tol,rel_tol) for k,v in expected.items())
    if isinstance(expected, list):
        # Preserve chronological order and row count; duplicate rows cannot pass.
        return isinstance(actual,list) and len(expected)==len(actual) and all(compare(e,a,abs_tol,rel_tol) for e,a in zip(expected,actual))
    return isinstance(actual,str) and expected==actual

def score(cases, predictions):
    index = {}
    for p in predictions:
        if p['id'] in index:
            raise ValueError('Duplicate prediction ID: '+p['id'])
        index[p['id']] = p
    unknown = sorted(set(index)-{c['id'] for c in cases})
    if unknown:
        raise ValueError('Unknown prediction IDs: '+str(unknown))
    rows=[]
    for c in cases:
        p=index.get(c['id'])
        numeric = p is not None and compare(c['expected']['answer'],p.get('answer'),c['abs_tolerance'],c['rel_tolerance'])
        provenance = p is not None and isinstance(p.get('sources'),list) and all(isinstance(s,str) for s in p['sources']) and len(p['sources'])==len(set(p['sources'])) and set(p['sources'])==set(c['expected']['sources'])
        rows.append({'id':c['id'],'family':c['family'],'present':p is not None,'answer_correct':numeric,
                     'sources_correct':provenance,'passed':numeric and provenance})
    latencies=[p['latency_seconds'] for p in predictions if isinstance(p.get('latency_seconds'),(int,float))
               and not isinstance(p['latency_seconds'],bool) and math.isfinite(p['latency_seconds']) and p['latency_seconds']>=0]
    return {'total':len(cases),'submitted':len(predictions),'passed':sum(r['passed'] for r in rows),
            'accuracy':sum(r['passed'] for r in rows)/len(cases) if cases else None,
            'answer_accuracy':sum(r['answer_correct'] for r in rows)/len(cases) if cases else None,
            'by_family':{f:{'passed':sum(r['passed'] for r in rows if r['family']==f),
                           'total':sum(r['family']==f for r in rows)} for f in sorted({c['family'] for c in cases})},
            'latency_samples':len(latencies),'latency_median_seconds':statistics.median(latencies) if latencies else None,
            'latency_p95_seconds':sorted(latencies)[math.ceil(.95*len(latencies))-1] if latencies else None,
            'details':rows,'scope':'structured answer and declared series provenance; not narrative or actual tool-trace verification'}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--split',choices=['dev','holdout'],default='dev')
    parser.add_argument('--predictions',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    benchmark=root/'benchmark/v1'
    manifest=json.loads((benchmark/'manifest.json').read_text(encoding='utf-8'))
    answer_path=benchmark/f'private/{args.split}_answers.json'
    expected_hash=manifest['files'][f'private/{args.split}_answers.json']
    if hashlib.sha256(answer_path.read_bytes()).hexdigest()!=expected_hash:
        raise ValueError('Reference answers changed after benchmark freeze')
    cases=json.loads(answer_path.read_text(encoding='utf-8'))
    predictions=json.loads(args.predictions.read_text(encoding='utf-8'))
    report=score(cases,predictions)
    report['reference_sha256']=expected_hash
    report['predictions_sha256']=hashlib.sha256(args.predictions.read_bytes()).hexdigest()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    print(f"{report['passed']}/{report['total']} passed; accuracy={report['accuracy']:.2%}")

if __name__=='__main__':
    main()
