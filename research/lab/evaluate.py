"""Unified v1 benchmark: original strict early events, paired daily metrics, exact costs.
Models may use different internal rules; this comparison fixes only output scoring.
"""
import math,statistics
from collections import defaultdict
from core import *
from data import load
from registry import open_registration
from runner import GRACE,Feed
def bp(a,b):return 10000*(a/b-1)
def net(a,b,s,fee=5,slip=2):
    x=a*(1+s*slip/10000);y=b*(1-s*slip/10000)
    return (s*10000*(y-x)-fee*(x+y))/a
def avg(x):return statistics.fmean(x) if x else None
def events(b,lo,hi):
    shock={}
    for t in sorted(b):
        if t-12*F in b and all(t-j*F in b for j in range(13)):
            r=bp(b[t]['c'],b[t-12*F]['c']);shock[t]=(1 if r>0 else -1) if abs(r)>=100-1e-8 else 0
    out=[]
    for t,s in shock.items():
        if not lo<=t<hi or not s or any(t-j*F not in shock or shock[t-j*F]==s for j in range(1,13)):continue
        first=next(t-j*F for j in range(11,-1,-1) if s*bp(b[t-j*F]['c'],b[t-12*F]['c'])>=25-1e-8)
        out.append(dict(t=t,side=s,first=first,finish=b[t]['c'],hit=None))
    return out
def pair(b,a,e):
    by={x['t']:x for x in a}
    for x in e:
        for t in range(x['t']-12*F,x['t']-F,F):
            y=by.get(t)
            if not y or y['hit'] is not None or y['side']!=x['side'] or t>=x['first']:continue
            if x['side']*bp(x['finish'],b[t]['c'])>=75-1e-8 and x['side']*bp(x['finish'],b[t+2*F]['o'])>=50-1e-8:
                x['hit']=t;y['hit']=x['t'];break
def summary(a,e):
    h=sum(x['hit'] is not None for x in a);n=len(a);ne=len(e)
    return dict(alerts=n,events=ne,hits=h,f1=2*h/(n+ne) if n+ne else None,recall=h/ne if ne else None,precision=h/n if n else None,false_alarm=1-h/n if n else None,
                miss_rate=1-h/ne if ne else None,accuracy=avg([x['right'] for x in a]),net_bp=avg([x['net_bp'] for x in a]),funded_n=sum(x['funded_bp'] is not None for x in a),funded_bp=avg([x['funded_bp'] for x in a if x['funded_bp'] is not None]))
def venue_eval(b,decisions,funding,lo,hi):
    # Original archive convention: events skip first 12 bars, alerts require labels in window.
    # Final event may occur in final 12 bars and be matched to an earlier alert.
    event=events(b,lo+12*F,hi);a=[];ready=0;censored=0
    for t in range(lo,hi-12*F,F):
        x=decisions.get(t)
        if x and x['status']=='ready':ready+=1
        if not x or not x['side']:continue
        if any(t+j*F not in b for j in range(13)):
            censored+=1;continue
        s=x['side'];entry=b[t+2*F]['o'];exit=b[t+12*F]['c'];n=net(entry,exit,s)
        sl=list(range((t+2*F)//(8*3600000)*(8*3600000)+8*3600000,t+13*F+1,8*3600000))
        funded=n-s*10000*sum(funding[z]['rate']*funding[z]['mark'] for z in sl)/entry if all(z in funding for z in sl) else None
        path=[s*bp(b[t+j*F]['c'],entry) for j in range(2,13)]
        a.append(dict(t=t,side=s,entry=entry,finish=exit,right=s*(exit-b[t]['c'])>0,delayed_right=s*(exit-entry)>0,net_bp=n,funded_bp=funded,mae_bp=min(0,*path),mfe_bp=max(0,*path),hit=None))
    pair(b,a,event)
    den=(hi-lo)//F-12;complete=sum(t in b for t in range(lo,hi,F));days=(hi-lo)//DAY
    quality=dict(expected_bars=(hi-lo)//F,bars=complete,bar_coverage=complete/((hi-lo)//F),expected_decisions=den,ready=ready,coverage=ready/den,censored=censored,
                 complete_days=sum(all(t in b for t in range(d,d+DAY,F)) for d in range(lo,hi,DAY)))
    sub={str(n):summary([x for x in a if n==0 or x['side']==n],[x for x in event if n==0 or x['side']==n]) for n in (0,1,-1)}
    costs=[dict(delay=d,fee=f,slip=l,net_bp=avg([net(b[x['t']+(1+d//5)*F]['o'],x['finish'],x['side'],f,l) for x in a])) for d in (0,5,10) for f in (2,5,10) for l in (0,2,5)]
    byday=[]
    for t in range(lo,hi,DAY):
        aa=[x for x in a if t<=x['t']<t+DAY];ee=[x for x in event if t<=x['t']<t+DAY]
        byday.append(dict(day=t//DAY,alerts=len(aa),events=len(ee),hits=sum(x['hit'] is not None for x in aa),net_sum=sum(x['net_bp'] for x in aa)))
    return dict(metrics=sub['0'],by_side={'long':sub['1'],'short':sub['-1']},quality=quality,costs=costs,days=byday,alerts=a,events=event)
def evaluate(root,dataset,decisions,output,clock=now):
    r=open_registration(root);s=r['spec'];m,rows,fund=load(dataset);ds=jsonl(decisions)
    keys=set()
    for x in ds:
        key=x['venue'],x['t'];need(key not in keys and x['registration_id']==r['registration_id'] and x['venue'] in s['venues'] and type(x['t']) is int and x['t']%F==0 and s['start']<=x['t']<s['end'],'bad decision key')
        need(type(x.get('side')) is int and x['side'] in (-1,0,1) and x['status'] in ('ready','missing') and (x['status']=='ready' or x['side']==0),'bad prediction');keys.add(key)
    if s['mode']=='historical':need(m['dataset_id']==s['dataset_id'],'historical snapshot mismatch')
    else:
        need(clock()>=s['end'],'labels locked until cohort end')
        need('fixture' not in m['kinds'] and all(x['kind']=='observed' or x['t']<ARCHIVE_END for x in rows),'invalid OOS dataset')
        # Sealed file must be identical to local receipts; no retrospective supplied predictions.
        receipts=[read(p) for p in (Path(root)/'sealed').glob('*.json')]
        need(sorted(ds,key=lambda x:(x['t'],x['venue']))==sorted(receipts,key=lambda x:(x['t'],x['venue'])),'not original sealed receipts')
        feed=Feed(rows)
        for x in ds:
            need(x['t']+F<=x['asof_ms']<=x['recorded_ms']<=x['t']+F+GRACE,'not time-sealed')
            h={v:feed.context(v,x['t'],s['lookback'],x['asof_ms']) for v in VENUES}
            need(x['context_sha']==digest(canonical(h)),'final dataset does not reproduce sealed visible context')
    result=dict(schema=SCHEMA,registration_id=r['registration_id'],spec=s,dataset_id=m['dataset_id'],decisions_sha=sha(decisions),policy=r['policy'],venues={})
    for k in s['venues']:
        b={x['t']:x for x in rows if x['venue']==k};d={x['t']:x for x in ds if x['venue']==k};f={x['t']:x for x in fund if x['venue']==k}
        if s['mode']=='prospective':
            # No alerts where original data was absent at prediction time.
            for x in d.values():
                if x['side']:need(x['t'] in b and b[x['t']]['available_ms']<=x['recorded_ms'],'signal without visible bar')
        result['venues'][k]=venue_eval(b,d,f,s['start'],s['end'])
    result['result_id']=digest(canonical(result));put(output,result);return result
