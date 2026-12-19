"""Score frozen predictions, including abstentions. No trade routing."""
from collections import defaultdict
from pathlib import Path
import sys
from model import (np,pd,read,tape,T,F,M,D,CUT,N,H,HERE,VENUES,SOURCES,
                   fit,prices,settlements,net,universe)


def paired(a,out):
    start = np.random.default_rng(2204).integers(90,size=(10000,13))
    draw = ((start[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    day = ((a.i-CUT)//D).to_numpy()
    def aggregate(x):
        return np.bincount(day,weights=x,minlength=90)[draw].sum(1)
    denom = aggregate(np.ones(len(a)))
    assert min(denom)>0
    for name,target,base,new in [
        ('A','dall','base_dall','p_all'),('B','second','base_second','p_second'),
        ('at30','d30','base_d30','p30'),('at45','d45','base_d45','p45'),
        ('at60','d60','base_d60','p60'),('end','d60','base_end','p_end'),
        ('risk_old','dall','update_no_risk','update'),
        ('risk_fresh','freshall','new_no_risk','new'),
        ('recheck','dall','p_all','update')]:
        x = (a[base]-a[target])**2
        y = (a[new]-a[target])**2
        gain = x-y
        lo,hi = np.quantile(aggregate(gain)/denom,[.003125,.996875])
        out['score'].append(dict(test=name,target=target,base=base,new=new,n=len(a),
            observed=a[target].mean(),pred=a[new].mean(),reference=x.mean(),model=y.mean(),
            gain=gain.mean(),lo=lo,hi=hi,primary=name in ('A','B')))


def independent(a):
    last = -100
    for i in a.i:
        keep = i-last>=13
        if keep:
            last = i
        yield keep


def summaries(a,out):
    keep = a.choice!=0
    half = a.later!=0
    yes = a.d30==1
    ok = a.valid
    overall = a.i>=CUT
    for label,mask in [('full',overall),('separate',np.array(list(independent(a)))),
                       ('long',a.side==1),('short',a.side==-1),
                       *((r,a.regime==r) for r in ['range','aligned','opposed']),
                       *((f'month{n+1}',(a.i-CUT)//(30*D)==n) for n in range(3))]:
        for choice,flag in [('all',overall),('retained',keep),('watch',~keep)]:
            z = a[mask&flag]
            good = z.d30==1
            out['direction'].append(dict(group=label,rule=choice,total=int(mask.sum()),n=len(z),
                n30=z.d30.sum(),n45=z.d45.sum(),n60=z.d60.sum(),persistent=z.dall.sum(),
                never=((z.d30+z.d45+z.d60)==0).sum(),new_leg=z.second.sum(),
                kept_at60=z.loc[good,'d60'].sum(),continued=z.loc[good,'second'].sum(),
                recovered=z.loc[~good,'d60'].sum(),turned=z.loc[~good,'second'].sum()))
        for rule,flag,target in [('initial30',keep,'d30'),('initial45',keep,'d45'),
                                ('initial60',keep,'d60'),('persistent',keep,'dall'),
                                ('later',half,'second'),('review',a.passed,'fresh30')]:
            n = mask.sum()
            full = a.loc[mask,target]
            chosen = a.loc[mask&flag,target]
            omitted = a.loc[mask&~flag,target]
            out['filter'].append(dict(group=label,rule=rule,total=n,kept=len(chosen),
                coverage=len(chosen)/n,raw=full.mean(),accuracy=chosen.mean(),right=chosen.sum(),
                wrong=len(chosen)-chosen.sum(),removed_right=omitted.sum(),
                removed_wrong=len(omitted)-omitted.sum()))
    for group,mask in [('all',overall),('valid',ok),('invalid',~ok),('pass',a.passed),
                       ('reject_valid',ok&~a.passed),('risk',a.risk),('ordinary',ok&~a.risk)]:
        z = a[mask]
        out['review'].append(dict(group=group,n=len(z),valid=z.valid.sum(),
            lost=int(z.lost.sum()),failure=z.lost.mean(),passed=z.passed.sum(),
            right30=z.d30.mean(),right60=z.d60.mean(),persistent=z.dall.mean(),
            fresh30=z.fresh30.mean(),fresh45=z.fresh45.mean(),fresh60=z.fresh60.mean(),
            fresh_all=z.freshall.mean()))
    for key,mask in [('all',overall),('30right',yes),('30other',~yes),
                     ('keep',half),('watch',~half),('lead_positive',a.lead>0),
                     ('lead_other',a.lead<=0)]:
        z = a[mask]
        out['legs'].append(dict(group=key,n=len(z),end60=z.d60.sum(),second=z.second.sum(),
            end_accuracy=((z.p_end>=.5)==z.d60).mean(),
            price_accuracy=((z.base_end>=.5)==z.d60).mean(),
            second_accuracy=((z.p_second>=.5)==z.second).mean(),
            base_accuracy=((z.base_second>=.5)==z.second).mean()))
    for p,y in [('p30','d30'),('p45','d45'),('p60','d60'),('p_all','dall'),
                ('p_second','second'),('p_end','d60'),('update','dall'),('new','freshall')]:
        group = np.digitize(a[p],[.45,.50,.55])
        for j,label in enumerate(['under45','45_50','50_55','55plus']):
            z = a[group==j]
            out['bins'].append(dict(model=p,bin=label,n=len(z),mean_p=z[p].mean(),
                                    observed=z[y].mean(),right=z[y].sum()))


def costs(a,m,cash,out):
    for origin,offset,flag,holds in [
        ('all',0,a.i>=CUT,H),('kept',0,a.choice!=0,H),
        ('review_all',5,a.i>=CUT,H),('passed',5,a.passed,H),
        ('second_all',30,a.i>=CUT,[30]),('second_kept',30,a.later!=0,[30])]:
        z = a[flag]
        i,s = z.i.to_numpy(),z.side.to_numpy()
        for wait in (0,1,5):
            start = (i+1)*5+offset+wait
            settlement = (start//480+1)*480
            for h in holds:
                x,y = prices(m,i,offset+wait,h) if wait else prices(m,i+offset//5,0,h)
                gross = 1e4*s*(y/x-1)
                cross = settlement<=start+h
                fund = np.zeros(len(x))
                fund[cross] = -1e4*s[cross]*cash[settlement[cross]//5]/x[cross]
                for sign in [0,1,-1]:
                    use = s==sign if sign else s!=0
                    fees = net(x,y,s)[use]
                    high = net(x,y,s,10,5)[use]
                    base = fees+fund[use]
                    if not use.any():
                        continue
                    out['costs'].append(dict(origin=origin,wait=wait,h=h,side=sign,n=use.sum(),
                        right=(gross[use]>0).sum(),flat=(gross[use]==0).sum(),
                        mean_bp=gross[use].mean(),after_cost=fees.mean(),settled=cross[use].sum(),
                        missing=(~np.isfinite(fund[use])).sum(),funding=fund[use].mean(),
                        net_bp=base.mean(),after_stress=(high+fund[use]).mean(),
                        positive=(base>0).mean() if np.isfinite(base).all() else np.nan))


def events(b,a,out):
    shocks = universe(b,CUT,N)
    for name,field in [('all','side'),('kept','choice')]:
        sent = {i:s for i,s in zip(a.i,a[field]) if s}
        used = set()
        for e,side,first,slots in shocks:
            hit = next((j for j in slots if sent.get(j)==side and j not in used),None)
            if hit is not None:
                used.add(hit)
                reason = 'hit'
            elif not slots:
                reason = 'no_slot'
            elif any(sent.get(j)==side for j in slots):
                reason = 'used'
            elif any(j in sent for j in slots):
                reason = 'opposite'
            else:
                reason = 'absent'
            out['event_rows'].append(dict(rule=name,end=e,side=side,first=first,slots=len(slots),
                                          match=hit,reason=reason))
        for side in (0,1,-1):
            alerts = sum(1 for x in sent.values() if not side or x==side)
            n = sum(1 for _,s,_,_ in shocks if not side or s==side)
            hits = sum(1 for j in used if not side or sent[j]==side)
            out['events'].append(dict(rule=name,side=side,events=n,signals=alerts,hits=hits,
                missed=n-hits,unmatched=alerts-hits,capture=hits/n if n else np.nan,
                miss=1-hits/n if n else np.nan,false_share=1-hits/alerts if alerts else np.nan))


def save(x,path):
    x.to_csv(path,index=False,float_format='%.17g',compression=dict(method='gzip',mtime=0)
             if path.suffix=='.gz' else None)


def run(src,dest):
    assert __debug__
    dest.mkdir(parents=True)
    tables = defaultdict(list)
    for k in VENUES:
        b,m,q,_,_ = tape(k)
        cash = settlements(k,b)
        for track in SOURCES:
            file = f'{k}-{track}.csv'
            f = read(src/file)
            a,coef = fit(f,b,m,q)
            save(a,dest/(file+'.gz'))
            out = defaultdict(list)
            paired(a,out)
            summaries(a,out)
            costs(a,m,cash,out)
            events(b,a,out)
            for name,rows in [('weights',coef),*out.items()]:
                frame = pd.DataFrame(rows)
                frame.insert(0,'track',track)
                frame.insert(0,'venue',k)
                tables[name].append(frame)
            print(k,track,len(a),flush=True)
    for name,frames in tables.items():
        save(pd.concat(frames,ignore_index=True),dest/(name+'.csv'))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
