"""Use all 181 possible integer-second receipts. No new signals or combined timestamps."""
from hashlib import sha256
from pathlib import Path
import sys

import pandas as pd
import numpy as np

from spot.source import HERE, ROOT, TEST, STEP, require
from spot.prints.collect import windows
from spot.prints.quote import SETTLE
from spot.transfer.archive import load, LENGTH
from spot.judgment import WAVES, read_pinned, SIDES

TICKS = np.arange(180,361)
PACK = {'method':'gzip','mtime':0,'compresslevel':8}


def reference(a,col,start):
    """First print within [start,start+10), tie broken by record ID upstream."""
    p = a[:,start:start+190,col+1]
    has = a[:,start:start+190,col]>0
    require(has.shape[1]==190,'truncated receipt band')
    idx = np.where(has,np.arange(190),190)
    take = np.minimum.accumulate(idx[:,::-1],axis=1)[:,::-1][:,:181]
    ok = take < np.arange(181)+10
    return np.where(ok,p[np.arange(len(a))[:,None],np.minimum(take,189)],0)


def quote_matrix(seconds, t, archive):
    require(len(seconds)==len(t),'different populations')
    q = {key:reference(seconds,col,delay)
         for name,col in [('any',0),('buy',9),('sell',11)]
         for key,delay in [('in_'+name,180),('out_'+name,1980)]}
    table = pd.read_csv(archive,float_precision='round_trip')
    stamps = (t[:,None]+TICKS*1000)
    cross = (stamps+1800000)//SETTLE - stamps//SETTLE
    for j,d in [(0,180),(-1,360)]:
        saved = table[(table.lag==d)&(table.t>=TEST)].reset_index(drop=True)
        np.testing.assert_array_equal(saved.t,t)
        for k,original in [('in_any','entry'),('out_any','end'),('in_buy','start_buy'),
                           ('in_sell','start_sell'),('out_buy','finish_buy'),('out_sell','finish_sell')]:
            np.testing.assert_array_equal(q[k][:,j],saved[original])
        require((cross==saved.events.values[:,None]).all(),'unexpected funding boundary')
        if j==0:
            fee = saved.funding_usdt.values[:,None]
        else:
            np.testing.assert_array_equal(fee[:,0],saved.funding_usdt)
    return q,fee


def input_data(cache,label):
    original = label=='hour'
    source = HERE/('quality' if original else 'transfer')/'locked/decisions.csv'
    f = pd.read_csv(source)
    if original:
        times, data = windows(cache,HERE/'prints/rollup.csv','perp',2170)
        q = HERE/'prints/results/quote.csv.gz'
        use = np.array(times)>=TEST
        np.testing.assert_array_equal(np.array(times)[use], f.t)
        seconds = data[use]
    else:
        q = HERE/'transfer/results/quotes.csv.gz'
        seconds = load(cache, HERE/'transfer/rollup.csv', LENGTH)
    return f, quote_matrix(seconds,f.t.values,q)


def policies(f):
    full = np.ones(len(f),bool)
    plans = {k:(np.sign(f[k].to_numpy()), full) for k in ['G','A','B']}
    if 'B_keep' in f:
        for k in ['G','A','B']:
            plans[k+'_on_B'] = plans[k][0], f.B_keep.values==1
    else:
        plans['short_rest'] = plans['G'][0],f.short_rest.values==1
    plans['F'] = plans['G'][0],(f.G.values<0)&(f.B.values>0)&(f.usable.values==1)
    return plans


def path(q, side, fee, style):
    s = side[:,None]
    if style=='any':
        a,b = q['in_any'],q['out_any']
    else:
        a = np.where(s>0,q['in_buy'],q['in_sell'])
        b = np.where(s>0,q['out_sell'],q['out_buy'])
    ok = (s!=0)&(a>0)&(b>0)
    right = ok & (s*(b-a)>0)
    gross = np.where(ok,1.e4*(s*(b-a)-s*fee*100)/np.maximum(a,1),np.nan)
    scale = 1+b/np.maximum(a,1)
    return right, ~ok, gross-7*scale, gross-15*scale


def match(t, waves, shift):
    # Events and signals each have at least a 60 minute cooldown.
    touch = waves.touch.values + 1000*shift
    receipt = t[:,None]+1000*TICKS
    j = np.searchsorted(touch, receipt+5*STEP)
    joined = np.minimum(j,len(waves)-1)
    return np.where((j<len(waves))&(touch[joined]<=receipt+30*STEP),waves.side.values[joined],0)


def measure(cache,label,waves):
    f,(q,fee) = input_data(cache,label)
    touch = {shift:match(f.t.values,waves,shift) for shift in (0,59)}
    trace, detail, summary, digests = [], [], [], []
    for key,val in sorted(q.items()):
        digests.append(dict(clock=label,field=key,rows=len(val),columns=val.shape[1],
                            sha256=sha256(val.astype('<i8').tobytes()).hexdigest()))
    for arm,(s,use) in policies(f).items():
        signals = s[use]
        hit = {shift:(signals[:,None]*a[use]) for shift,a in touch.items()}
        for style in ['any','side']:
            key = dict(clock=label,model=arm,reference=style)
            good,no,net,stress = [a[use] for a in path(q,s,fee,style)]
            n = len(good)
            local = good.sum(1)
            dual = good[:,0] & good[:,-1]
            stable = good.all(1)
            ledger = pd.DataFrame(dict(**key,t=f.t.values[use],sign=signals,correct_seconds=local,
                  missing=no.sum(1),right180=good[:,0].astype(int),right360=good[:,-1].astype(int),
                  transitions=(good[:,1:]!=good[:,:-1]).sum(1),mean_net_bp=np.nanmean(net,axis=1)))
            detail.append(ledger)
            values = dict(**key,lag=TICKS,n=n,right=good.sum(0),missing=no.sum(0),net_bp=np.nanmean(net,axis=0),
                          stress_bp=np.nanmean(stress,axis=0))
            for shift,h in hit.items():
                values['aligned'+str(shift)] = (h>0).sum(0)
                values['opposite'+str(shift)] = (h<0).sum(0)
                values['miss'+str(shift)] = len(waves)-(h!=0).sum(0)
            trace.append(pd.DataFrame(values))
            for direction,sign in SIDES:
                sel = signals==sign if sign else np.ones(n,bool)
                size = int(sel.sum())
                if not size:
                    continue
                x = local[sel]
                counts = good[sel].sum(0)
                both_wrong = (~good[sel,0]) & (~good[sel,-1])
                summary.append(dict(**key,side=direction,n=size,per_month=size/24,
                     first=counts[0],last=counts[-1],all_lags=int(stable[sel].sum()),endpoints=int(dual[sel].sum()),
                     both_but_fail=int((dual[sel]&~stable[sel]).sum()),
                     neither_but_hit=int((both_wrong&(x>0)).sum()),never=int((x==0).sum()),
                     mixed=int(((x>0)&(x<len(TICKS))).sum()),worst=int(counts.min()),best=int(counts.max()),
                     average=float(x.mean()/len(TICKS)),missing=int(no[sel].sum()),
                     net_bp=np.nanmean(net[sel]),stress_bp=np.nanmean(stress[sel]),
                     oracle480=(np.sort(x)[-480:].sum()/(480.*len(TICKS)) if size>=480 else np.nan)))
    return dict(summary=pd.DataFrame(summary),trace=pd.concat(trace,ignore_index=True),
                rows=pd.concat(detail,ignore_index=True),digests=pd.DataFrame(digests))


def run(standard,quarter,out):
    for label in ['PRINT_RESULT','QA_LOCK','TRANSFER_LOCK','TRANSFER_RESULTS']:
        for row in (HERE/(label+'.sha256')).read_text().splitlines():
            h,p = row.split()
            require(sha256((HERE/p).read_bytes()).hexdigest()==h,p)
    waves = read_pinned(ROOT/'observed/primary_waves.csv.gz',WAVES)
    waves = waves[waves.touch>=TEST]
    results = [measure(cache,k,waves) for k,cache in [('hour',standard),('quarter',quarter)]]
    out.mkdir()
    for k in results[0]:
        table = pd.concat([z[k] for z in results],ignore_index=True)
        packed = k in ['trace','rows']
        table.to_csv(out/(k+('.csv.gz' if packed else '.csv')),index=False,float_format='%.14g',
                     compression=PACK if packed else None)
        if k=='summary':
            print(table.query("reference=='any' and side=='all'")[
                'clock model n first last endpoints all_lags both_but_fail mixed average worst best oracle480'.split()
            ].to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
