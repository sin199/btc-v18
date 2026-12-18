"""Post-maturity evaluation. Fixed date cohort, per-venue paired bootstrap, risk labels."""
import argparse,csv,json,math
from pathlib import Path
import numpy as np
from sklearn.metrics import roc_auc_score,average_precision_score,log_loss
from sklearn.linear_model import LogisticRegression
F=300000;DAY=86400000
NAMES=['Neutral','V18']
def bp(a,b):return 10000*(a/b-1)
def net(entry,finish,s,fee=5,slip=2):
    a=entry*(1+s*slip/10000);b=finish*(1-s*slip/10000)
    return (s*10000*(b-a)-fee*(a+b))/entry
def events(bars,start,end):
    c={t:r['c'] for t,r in bars.items()}
    shock={}
    for t in sorted(c):
        if t-12*F in c:
            r=bp(c[t],c[t-12*F]);shock[t]=int(np.sign(r)) if abs(r)>=100-1e-8 else 0
    out=[]
    for t,s in shock.items():
        if not(start<=t<end) or not s or any(t-j*F not in shock or shock[t-j*F]==s for j in range(1,13)):continue
        if any(t-j*F not in c for j in range(13)):continue
        first=next(u for u in range(t-11*F,t+F,F) if s*bp(c[u],c[t-12*F])>=25-1e-8)
        out.append(dict(t=t,side=s,first=first,finish=c[t],hit=None))
    return out
def match(bars,alerts,ev):
    used=set()
    for e in ev:
        for a in alerts:
            t=a['t'];s=a['side']
            if t in used or s!=e['side'] or not 2*F<=e['t']-t<=12*F or t>=e['first']:continue
            if s*bp(e['finish'],bars[t]['c'])<75-1e-8 or s*bp(e['finish'],bars[t+2*F]['o'])<50-1e-8:continue
            e['hit']=t;a['hit']=e['t'];used.add(t);break
    return alerts,ev
def read_bars(p):
    out={}
    for r in csv.DictReader(p.open()):
        t=int(r['t'])
        if t in out:raise ValueError('duplicate bars')
        out[t]={x:float(r[x]) for x in ['o','h','l','c','index','mark']}
    return out
def summary(a,e):
    h=sum(x['hit'] is not None for x in a)
    return dict(alerts=len(a),events=len(e),hits=h,f1=2*h/(len(a)+len(e)) if len(a)+len(e) else None,
        recall=h/len(e) if e else None,false_alarm=1-h/len(a) if a else None,
        accuracy=np.mean([x['right'] for x in a]).item() if a else None,net=np.mean([x['net'] for x in a]).item() if a else None)
def risk_metrics(rows,base):
    if not rows:return {'n':0}
    y=np.array([r['hit'] for r in rows],int);p=np.array([r['p'] for r in rows]);g=np.array([r['risk'] for r in rows],bool)
    b=float(np.mean((p-y)**2));ref=float(np.mean((base-y)**2))
    high=float(y[g].mean()) if g.any() else None;low=float(y[~g].mean()) if (~g).any() else None
    bins=np.minimum((p*10).astype(int),9)
    ece=sum(np.sum(bins==i)/len(y)*abs(p[bins==i].mean()-y[bins==i].mean()) for i in range(10) if np.any(bins==i))
    both=len(set(y))==2
    result=dict(n=len(y),hits=int(y.sum()),recovered=int(sum(r['recovered'] for r in rows)),high_n=int(g.sum()),low_n=int((~g).sum()),high_rate=high,low_rate=low,
                rr=high/low if low and high is not None else None,brier=b,bss=1-b/ref if ref else None,ece=float(ece),
                auc=float(roc_auc_score(y,p)) if both else None,pr_auc=float(average_precision_score(y,p)) if both else None,
                logloss=float(log_loss(y,p,labels=[0,1])))
    if both:
        z=np.log(np.clip(p,1e-12,1-1e-12)/np.clip(1-p,1e-12,1))
        fit=LogisticRegression(C=np.inf,max_iter=1000).fit(z.reshape(-1,1),y)
        result.update(calibration_intercept=float(fit.intercept_[0]),calibration_slope=float(fit.coef_[0,0]))
        cov=np.array([[r['danger'],math.log(max(r['volatility'],1e-12)),r['distance']/max(r['volatility'],1e-12),r['move'],r['side']] for r in rows])
        sd=np.maximum(cov.std(0),1e-12);x=(cov-cov.mean(0))/sd
        fit=LogisticRegression(C=np.inf,max_iter=1000).fit(x,y)
        result['adjusted_risk_coef']=float(fit.coef_[0,0])
    return result
def risk_bootstrap(rows,base,days,w):
    table=np.zeros((len(days),6))
    for r in rows:
        j=days.index(r['t']//DAY);g=int(r['risk']);y=int(r['hit'])
        table[j,g*2]+=1;table[j,g*2+1]+=y
        table[j,4]+=(r['p']-y)**2;table[j,5]+=(base-y)**2
    t=w@table
    with np.errstate(divide='ignore',invalid='ignore'):
        return (t[:,3]/t[:,2])/(t[:,1]/t[:,0]),1-t[:,4]/t[:,5]
def weights(days,block):
    rng=np.random.default_rng(181702);n=len(days)
    ix=((rng.integers(0,n,(10000,(n+block-1)//block))[:,:,None]+np.arange(block))%n).reshape(10000,-1)[:,:n]
    w=np.zeros((10000,n));np.add.at(w,(np.arange(10000)[:,None],ix),1);return w
def interval(x):
    x=x[np.isfinite(x)]
    return dict(valid=len(x),ci=np.quantile(x,[.00625,.99375]).tolist() if len(x)>=9900 else None)
def test(a,e,days,w):
    t=np.zeros((len(days),4))
    for r in a:
        j=days.index(r['t']//DAY);t[j,0]+=1;t[j,1]+=r['hit'] is not None;t[j,2]+=r['net']
    for r in e:t[days.index(r['t']//DAY),3]+=1
    z=w@t
    with np.errstate(divide='ignore',invalid='ignore'):
        return 2*z[:,1]/(z[:,0]+z[:,3]),z[:,2]/z[:,0]
def run(bars,records,freeze,k,funding=None):
    start,end=freeze['start_ms'],freeze['end_ms']
    # Predeclared trimmed cohort: same 60-min buffer at either edge; no future event labels after expiry.
    lo,hi=start+12*F,end-12*F
    ebase=events(bars,lo,hi)
    selected=[r for r in records if lo<=r['t']<hi]
    by={};all_alerts={};all_events={}
    for name in NAMES:
        a=[]
        for r in selected:
            t=r['t'];s=r['models'].get(name,{}).get('side',0)
            if not s or any(t+j*F not in bars for j in range(13)):continue
            entry=bars[t+2*F]['o'];finish=bars[t+12*F]['c']
            funded=None
            if funding is not None:
                slots=range(((t+2*F)//(8*3600000)+1)*8*3600000,t+13*F+1,8*3600000)
                if all(z in funding for z in slots):funded=net(entry,finish,s)-s*10000*sum(funding[z][0]*funding[z][1] for z in slots)/entry
            a.append(dict(t=t,side=s,entry=entry,finish=finish,right=s*(finish-bars[t]['c'])>0,net=net(entry,finish,s),funded=funded,hit=None))
        a,e=match(bars,a,[dict(x) for x in ebase]);all_alerts[name]=a;all_events[name]=e
        by[name]=summary(a,e)
        by[name]['funded_n']=sum(x['funded'] is not None for x in a)
        vals=[x['funded'] for x in a if x['funded'] is not None]
        by[name]['funded_mean']=float(np.mean(vals)) if vals else None
        by[name]['stress']=[dict(delay=d,fee=f,slip=l,net=float(np.mean([net(bars[x['t']+(d//5+1)*F]['o'],x['finish'],x['side'],f,l) for x in a])) if a else None) for d in [0,5,10] for f in [2,5,10] for l in [0,2,5]]
    risk=[]
    for r in selected:
        q=r.get('risk');t=r['t']
        if not q or q['invalid'] or any(t+j*F not in bars for j in range(6)):continue
        hit=any(q['side']*(bars[t+j*F]['c']-q['limit'])<=0 for j in range(1,6))
        right=q['side']*(bars[t+5*F]['c']-q['reference'])>0
        risk.append(dict(q,t=t,hit=hit,right=right,recovered=hit and right,net=net(bars[t+F]['o'],bars[t+5*F]['c'],q['side']),late_net=net(bars[t+2*F]['o'],bars[t+5*F]['c'],q['side'])))
    base=freeze['models'][k]['risk_baseline'];rm=risk_metrics(risk,base)
    days=list(range(start//DAY,end//DAY));tests={}
    for block in [7,3]:
        w=weights(days,block);n1,n2=test(all_alerts['Neutral'],all_events['Neutral'],days,w);v1,v2=test(all_alerts['V18'],all_events['V18'],days,w)
        rr,bss=risk_bootstrap(risk,base,days,w)
        tests[str(block)]=dict(f1=interval(n1-v1),net=interval(n2-v2),rr=interval(rr),bss=interval(bss))
    expected=(hi-lo)//F;complete=sum(t in bars for t in range(lo,hi,F))
    ready=sum(r['status']=='ready' for r in selected)
    quality=dict(expected=expected,bars=complete,ready=ready,coverage=complete/expected,common=ready/expected)
    complete_days=sum(all(t in bars for t in range(day*DAY,(day+1)*DAY,F)) for day in days)
    quality['complete_days']=complete_days
    enough=complete_days>=25 and complete/expected>=.999 and ready/expected>=.98 and len(ebase)>=100 and all(by[n]['alerts']>=150 for n in NAMES)
    return dict(venue=k,summary=by,quality=quality,tests=tests,risk=rm,alerts=all_alerts,events=all_events,risk_rows=risk,minimum_neutral=enough,
                minimum_risk=complete_days>=25 and complete/expected>=.999 and rm['n']>=200 and rm.get('hits',0)>=40 and min(rm.get('high_n',0),rm.get('low_n',0))>=50)
def main():
    p=argparse.ArgumentParser();p.add_argument('bars',type=Path);p.add_argument('decisions',type=Path);p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);p.add_argument('--funding',type=Path);p.add_argument('--fixture',action='store_true');a=p.parse_args()
    freeze=json.loads(Path(__file__).with_name('freeze.json').read_text())
    import time
    from register import registered
    if not a.fixture and (not registered(freeze) or time.time()*1000<freeze['end_ms']):raise SystemExit('evaluation locked until registered cohort expires')
    records=[json.loads(l) for l in a.decisions.read_text().splitlines()];
    if not a.fixture and any(r.get('fixture',True) or r.get('recorded_ms',0)<r['end'] or r.get('recorded_ms',0)>r['end']+60000 for r in records):raise ValueError('not a prospective sealed decision')
    ts=[r['t'] for r in records]
    if ts!=sorted(set(ts)) or any(r['venue']!=a.venue for r in records):raise ValueError('decision key')
    fund=None
    if a.funding:
        fund={int(r['ts_ms']):(float(r['rate']),float(r['mark'])) for r in csv.DictReader(a.funding.open())}
    result=run(read_bars(a.bars),records,freeze,a.venue,fund);result['fixture']=a.fixture; modes=set(r['mode'] for r in records); assert len(modes)==1; result['mode']=modes.pop()
    with a.output.open('x') as f:json.dump(result,f,allow_nan=False,indent=2)
if __name__=='__main__':main()
