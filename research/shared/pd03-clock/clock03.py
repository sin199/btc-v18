"""PD-03 causal feature bank, independent daily budgets and offline evaluation."""
from pathlib import Path
import argparse
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'w09-diagnosis'))
from audit09 import universe, net, np, pd

D = 288
N, LO = 365*D,95*D
POLICIES = ['RV','Clock']


def tapes():
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=HERE,check=True)
    early = pd.read_csv(HERE/'../w11-expansion/inputs/earlier.csv.gz',float_precision='round_trip')
    for k,name in [('bn','binance.bin'),('okx','okx.bin')]:
        old = early.loc[early.venue==k,list('tohlcv')].to_numpy()
        new = np.fromfile(HERE/'../..'/name,'<f8').reshape(N,-1)[:,:6]
        for start,b in [('2024-12-16',old),('2025-12-16',new)]:
            assert b.shape==(N,6) and np.isfinite(b).all()
            assert (b[:,1:5]>0).all() and (b[:,5]>=0).all()
            np.testing.assert_array_equal(b[:,0],pd.Timestamp(start).value//10**6+300000*np.arange(N))
            yield k,start,b


def features(b):
    c = pd.Series(b[:,4])
    ok = pd.Series(b[:,5]>0)
    sq = np.log(c/c.shift())**2
    rv = sq.rolling(12).sum().pow(.5)
    base = (sq.rolling(D).sum()/24).pow(.5)
    # Anchor this quantity at its last observed close, not the start of its horizon.
    ratio = (rv/base.shift(12).where(base.shift(12)>0)).where(ok.rolling(301).sum()==301)
    lags = pd.concat([ratio.shift(k*7*D-12) for k in range(1,9)],axis=1)
    med = lags.median(axis=1)
    ready = (lags.count(axis=1)>=6)&(ok.rolling(13).sum()==13)
    return pd.DataFrame({'RV':rv.where(ready),'Clock':(rv*med).where(ready),
                         'side':np.sign(c-c.shift(12)).fillna(0).astype(int)})


def emit(frame,label):
    last = -100
    sent,days = {},[]
    scores,side = frame[label].to_numpy(),frame.side.to_numpy()
    for day in range(95,365):
        lo,hi = day*D,min((day+1)*D,N-12)
        history = scores[lo-30*D:lo]
        threshold = np.nanquantile(history,.98)
        assert np.isfinite(threshold)
        raw = np.flatnonzero((scores[lo:hi]>=threshold)&(side[lo:hi]!=0))+lo
        issued = blocked = 0
        for i in raw:
            if issued==4:
                break
            if i-last<=6:
                blocked += 1
                continue
            last = i
            issued += 1
            sent[int(i)] = int(side[i])
        days.append(dict(day=day,cut=threshold,raw=len(raw),sent=issued,cooldown=blocked,
                         capped=len(raw)-issued-blocked,missing=np.isnan(scores[lo:hi]).sum()))
    return sent,pd.DataFrame(days)


def match(events,sent,signed):
    used,rows = set(),[]
    for e,s,f,slots in events:
        valid = [i for i in slots if i in sent and (not signed or sent[i]==s)]
        i = next((j for j in valid if j not in used),None)
        reason = ('matched' if i is not None else 'no_window' if not slots else
                  'used' if valid else 'opposite' if any(j in sent for j in slots) else 'silent')
        if i is not None:
            used.add(i)
        rows.append(dict(e=e,side=s,first=f,i=i,reason=reason,
                         lead_s=(f-i)*300 if i is not None else np.nan,
                         possible=any(f-j>=3 for j in slots)))
    return pd.DataFrame(rows)


def settle(b,sent):
    rows = []
    for i,s in sent.items():
        for lag in [0,1,2]:
            x,y = b[i+1+lag,1],b[i+12,4]
            ok = b[i+1+lag,5]>0 and b[i+12,5]>0
            rows.append(dict(i=i,decision_ms=int(b[i,0])+300000,side=s,delay_min=lag*5,
                valid=ok,correct=int(s*(y-x)>0) if ok else np.nan,
                **{f'bp{f+l}':net(x,y,s,f,l) if ok else np.nan for f,l in [(0,0),(5,2),(10,5)]}))
    return pd.DataFrame(rows)


def metrics(m,n,delay):
    lead = m.lead_s-delay if delay<90 else pd.Series(np.nan,index=m.index)
    count = n if delay<90 else 0
    early = (lead>=600).sum()
    return dict(delay_s=delay,received=count,expired=n-count,events=len(m),hits=lead.count(),
                early=early,up_early=((lead>=600)&(m.side==1)).sum(),
                down_early=((lead>=600)&(m.side==-1)).sum(),
                missed=len(m)-lead.count(),missed_early=len(m)-early,unmatched=count-lead.count(),
                early_f1=2*early/(count+len(m)))


def compare(days,metrics_by_policy):
    raw = np.random.default_rng(191203).integers(0,270,(10000,39))
    ix = ((raw[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    sims = []
    for frame in days:
        nums = 2*frame.early.to_numpy()[ix].sum(1)
        dens = (frame.sent+frame.events).to_numpy()[ix].sum(1)
        sims.append(np.divide(nums,dens,out=np.full(len(ix),np.nan),where=dens>0))
    v = sims[1]-sims[0]
    v = v[np.isfinite(v)]
    lo,hi = np.quantile(v,[.00625,.99375])
    a,b = metrics_by_policy
    ok = (len(v)>=9900 and lo>0 and b['early']>a['early'] and b['unmatched']<=a['unmatched']
          and b['received']<=a['received']*1.05)
    return dict(delta=b['early_f1']-a['early_f1'],lo=lo,hi=hi,valid=len(v),timing_pass=ok)


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use assertions and a fresh output directory')
    out = {k:[] for k in ['daily','ledger','events','metrics','costs','tests']}
    for venue,start,b in tapes():
        frame = features(b)
        events = universe(b,LO,N)
        blocks,main_stats,strict,returns = [],[],[],[]
        for policy in POLICIES:
            meta = dict(venue=venue,start=start,policy=policy)
            sent,days = emit(frame,policy)
            ledger = settle(b,sent)
            out['ledger'].append(ledger.assign(**meta))
            for lag,g in ledger.groupby('delay_min'):
                for side in [0,1,-1]:
                    a = g if not side else g[g.side==side]
                    out['costs'].append(dict(**meta,delay_min=lag,side=side,n=len(a),invalid=(~a.valid).sum(),
                        accuracy=a.correct.mean(),gross=a.bp0.mean(),net=a.bp7.mean(),stress=a.bp15.mean()))
            returns.append(ledger[ledger.delay_min==5].bp7.mean())
            for mode in ['timing','signed']:
                m = match(events,sent,mode=='signed')
                out['events'].append(m.assign(**meta,mode=mode))
                for delay in [0,15,89,90]:
                    r = metrics(m,len(sent),delay)
                    out['metrics'].append(dict(**meta,mode=mode,**r))
                    if delay==15:
                        (main_stats if mode=='timing' else strict).append(r)
                if mode=='timing':
                    days['events'] = np.bincount(m.e//D-95,minlength=270)
                    days['early'] = np.bincount(m.loc[m.lead_s>=615,'e']//D-95,minlength=270)
            blocks.append(days)
            out['daily'].append(days.assign(**meta))
        test = compare(blocks,main_stats)
        out['tests'].append(dict(venue=venue,start=start,**test,
            direction_pass=test['timing_pass'] and strict[1]['early']>=strict[0]['early'] and returns[1]>0))
    dest.mkdir(parents=True)
    for name,parts in out.items():
        table = pd.concat(parts,ignore_index=True) if isinstance(parts[0],pd.DataFrame) else pd.DataFrame(parts)
        table.to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
