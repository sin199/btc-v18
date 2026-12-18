"""No promotion, expiry override, or execution; separate research-only gate decisions."""
import json,argparse
from pathlib import Path
def gate(r):
    s=r['summary'];n=s['Neutral'];v=s['V18'];t=r['tests']['7'];q=r['risk']
    ci=lambda k:t[k]['ci']
    neutral='INSUFFICIENT'
    if r['minimum_neutral'] and ci('f1') and ci('net'):
        neutral='PASS' if n['f1']-v['f1']>=.01 and ci('f1')[0]>0 and ci('net')[0]>-2 and n['recall']>=v['recall'] and n['false_alarm']<=v['false_alarm']+.02 else 'NOT_PASSED'
    risk='INSUFFICIENT'
    if r['minimum_risk'] and ci('rr') and q.get('rr') is not None:
        risk='NOT_PASSED'
        if q['rr']>=1.5 and ci('rr')[0]>1:
            risk='RANK_ONLY'
            if ci('bss') and ci('bss')[0]>0 and q['ece']<=.05 and .8<=q.get('calibration_slope',-1)<=1.2 and abs(q.get('calibration_intercept',99))<=.2 and q.get('adjusted_risk_coef',-1)>0:
                risk='CALIBRATION_PASS_CONDITIONAL_V15'
    return dict(neutral=neutral,risk=risk,positive_net=n['net'] is not None and n['net']>0)
def main():
    p=argparse.ArgumentParser();p.add_argument('bn',type=Path);p.add_argument('okx',type=Path);a=p.parse_args()
    b,o=[json.loads(x.read_text()) for x in [a.bn,a.okx]]
    if [b['venue'],o['venue']]!=['bn','okx'] or b['fixture'] or o['fixture'] or any(r.get('mode')!='full' for r in [b,o]):raise SystemExit('only real full-mode pair allowed')
    res={r['venue']:gate(r) for r in [b,o]}
    print(json.dumps(res,indent=2))
if __name__=='__main__':main()
