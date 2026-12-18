"""Separate V17.1 risk target; no directional leaderboard or trading action."""
import argparse,math,tempfile
from collections import defaultdict
from core import *
from data import load
BASE={'bn':-1.5384021393173486,'okx':-1.594906613145563}
def sigmoid(z):
    return 1/(1+math.exp(-z)) if z>=0 else math.exp(z)/(1+math.exp(z))
def validate(candidate,k,t):
    q=candidate
    need(isinstance(q,dict) and set(q)=={'side','limit','probability','threshold_high','invalid','reference','origin_t','review_t','horizon_bars','danger','base_log_odds'},'risk candidate fields')
    need(type(q['side']) is int and q['side'] in (-1,1) and q['origin_t']==t-F and q['review_t']==t and q['horizon_bars']==5,'risk candidate clock')
    need(all(finite(q[x]) for x in ('limit','reference','probability','danger','base_log_odds')) and min(q['limit'],q['reference'])>0 and 0<=q['probability']<=1,'risk numeric')
    need(abs(q['base_log_odds']-BASE[k])<1e-12 and abs(q['probability']-sigmoid(q['danger']+BASE[k]))<1e-12,'V17 probability mapping')
    need(type(q['threshold_high']) is bool and q['threshold_high']==(q['danger']>=.32),'V17 high risk mapping')
    need(type(q['invalid']) is bool and q['invalid']==(q['side']*(q['reference']-q['limit'])<=0),'invalid-at-review mapping')
    return q
def avg(a):return sum(a)/len(a) if a else None
def metrics(rows,k):
    from sklearn.metrics import roc_auc_score,average_precision_score
    y=[int(x['hit']) for x in rows];p=[x['probability'] for x in rows]
    n=len(y);base=sigmoid(BASE[k]);brier=avg([(a-b)**2 for a,b in zip(p,y)])
    ref=avg([(base-z)**2 for z in y]);bins=[]
    for i in range(10):
        a=[x for x in rows if min(9,int(x['probability']*10))==i]
        bins.append(dict(bin=i,count=len(a),predicted=avg([x['probability'] for x in a]),actual=avg([int(x['hit']) for x in a])))
    high=[int(x['hit']) for x in rows if x['threshold_high']];low=[int(x['hit']) for x in rows if not x['threshold_high']]
    hr,lr=avg(high),avg(low)
    return dict(n=n,hits=sum(y),high_n=len(high),low_n=len(low),high_rate=hr,low_rate=lr,risk_ratio=hr/lr if hr is not None and lr else None,
                brier=brier,brier_ref=ref,bss=1-brier/ref if ref else None,ece=sum(z['count']*abs(z['predicted']-z['actual']) for z in bins if z['count'])/n if n else None,
                auc=float(roc_auc_score(y,p)) if len(set(y))==2 else None,pr_auc=float(average_precision_score(y,p)) if len(set(y))==2 else None,
                logloss=avg([-z*math.log(max(a,1e-15))-(1-z)*math.log(max(1-a,1e-15)) for a,z in zip(p,y)]),bins=bins)
def evaluate_risk(bars,decisions,k,start,end):
    out=[];invalid=0;censored=0;candidate_n=0
    # Full same-cohort maturity; review itself is not counted as a future failure.
    for r in decisions:
        t=r['t'];q=r.get('risk_candidate')
        if not q or not start<=t<end-5*F:continue
        validate(q,k,t);candidate_n+=1
        if t not in bars or abs(q['reference']-bars[t]['c'])>1e-8:raise ValueError('risk reference does not match review close')
        if q['invalid']:invalid+=1;continue
        if any(t+j*F not in bars for j in range(1,6)):censored+=1;continue
        hit=any(q['side']*(bars[t+j*F]['c']-q['limit'])<=0 for j in range(1,6))
        out.append(dict(q,t=t,hit=hit,recovered=hit and q['side']*(bars[t+5*F]['c']-q['reference'])>0))
    m=metrics(out,k)
    return dict(candidate_n=candidate_n,invalid_at_review=invalid,censored=censored,metrics=m,rows=out,
                minimum_samples=m['n']>=200 and m['hits']>=40 and min(m['high_n'],m['low_n'])>=50 and censored==0)
def package(history,output):
    import shutil
    from registry import HERE
    src=Path(history)/'versions/v17/src';output=Path(output)
    # Verified immutable source hashes of the history branch.
    expected={'muse-v15.txt':'6effcc279a1028e7bc60deff214bef7f149e56473d4f10bc320d36f28ebf5900','v17.js':'1106d58a2379797ce35c688e2b5131744217cf9ef4b7f37ccb8015f5b61e7c9b','v17-bn.json':'2d4719b249341315a61d1c0ca23c69e1ca7b83ab796b271820d63864fec0ab4f','v17-okx.json':'879968af73c7d6e89846aa3eb3483179b27596fee7bd6c4da2a8c604d1eba65b'}
    need(all(sha(src/x)==v for x,v in expected.items()),'original risk source hash mismatch')
    output.mkdir(parents=True,exist_ok=False)
    for x in expected:shutil.copyfile(src/x,output/x)
    shutil.copyfile(HERE/'models/v17-risk/model.mjs',output/'model.mjs')
    put(output/'provenance.json',dict(kind='conditional-v17-risk',source_commit='24c949d38e00ae6fd6a97fd3a777c15f384f30eb',v15_training_cutoff_verified=False,files=expected))
def main():
    p=argparse.ArgumentParser(description=__doc__);sp=p.add_subparsers(dest='cmd',required=True)
    a=sp.add_parser('package');a.add_argument('history',type=Path);a.add_argument('output',type=Path)
    a=sp.add_parser('evaluate')
    for x in ('experiment','dataset','decisions','output'):a.add_argument(x,type=Path)
    a=p.parse_args()
    if a.cmd=='package':package(a.history,a.output);return
    from evaluate import evaluate
    from registry import open_registration
    r=open_registration(a.experiment);s=r['spec']
    need(read(a.experiment/'model/provenance.json').get('kind')=='conditional-v17-risk','not original V17 risk package')
    # Reuse strict sealed decision, context, maturity and dataset checks. 
    with tempfile.TemporaryDirectory() as d:verified=evaluate(a.experiment,a.dataset,a.decisions,Path(d)/'direction.json')
    m,rows,_=load(a.dataset);ds=jsonl(a.decisions)
    result=dict(registration_id=r['registration_id'],dataset_id=m['dataset_id'],decisions_sha=sha(a.decisions),
                direction_validation_id=verified['result_id'],status='CONDITIONAL_V15_TRAINING_CUTOFF_UNVERIFIED',venues={})
    for k in s['venues']:
        result['venues'][k]=evaluate_risk({x['t']:x for x in rows if x['venue']==k},[x for x in ds if x['venue']==k],k,s['start'],s['end'])
    result['result_id']=digest(canonical(result));put(a.output,result)
if __name__=='__main__':main()
