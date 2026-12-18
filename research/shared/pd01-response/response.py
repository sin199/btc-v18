"""PD-01, deterministic close decisions with separate offline settlement."""
import argparse
from pathlib import Path
import subprocess
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BAR, DAY, YEAR = 300000, 288, 365
POLICIES = ('response','follow','fade','first')
COSTS = ((0,0),(5,2),(10,5))


def tapes():
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=HERE,check=True)
    old = pd.read_csv(HERE/'../w11-expansion/inputs/earlier.csv.gz',float_precision='round_trip')
    for venue,file,width in [('bn','binance.bin',10),('okx','okx.bin',9)]:
        first = old[old.venue==venue][['t','o','h','l','c','v']].to_numpy()
        second = np.fromfile(HERE/'../..'/file,dtype='<f8').reshape(-1,width)[:,:6]
        for start,b in [('2024-12-16',first),('2025-12-16',second)]:
            assert b.shape==(DAY*YEAR,6) and np.isfinite(b).all()
            np.testing.assert_array_equal(b[:,0],pd.Timestamp(start).value//10**6+np.arange(len(b))*BAR)
            assert (b[:,1:5]>0).all() and (b[:,5]>=0).all()
            assert (b[:,2]>=b[:,[1,4]].max(1)).all() and (b[:,3]<=b[:,[1,4]].min(1)).all()
            yield venue,start,b


def decide(previous,today):
    """Pure signal function. today may end exactly at the decision close."""
    if len(previous)!=DAY or (previous[:,5]<=0).any():
        return dict(state='bad_previous')
    high,low = previous[:,2].max(),previous[:,3].min()
    info = dict(high=high,low=low)
    for j,row in enumerate(today):
        if row[5]<=0:
            return dict(info,state='bad_prefix')
        up,down = row[2]>high,row[3]<low
        if not (up or down):
            continue
        info.update(offset=j)
        if up and down:
            return dict(info,state='both')
        if j==DAY-1:
            return dict(info,state='late')
        if j+1==len(today):
            return dict(info,state='waiting')
        _,_,h,l,c,v = today[j+1]
        if v<=0:
            return dict(info,state='bad_prefix')
        if (up and l<low) or (down and h>high):
            return dict(info,state='opposite')
        if c in (high,low):
            return dict(info,state='equal')
        side = 1 if up else -1
        held = c>high or c<low
        return dict(info,state='held' if held else 'returned',breach=side,signal=side if held else -side)
    return dict(info,state='quiet')


def decisions(b):
    for d in range(1,YEAR-1):
        base = d*DAY
        prev,today = b[base-DAY:base],b[base:base+DAY]
        row = decide(prev,today)
        row.update(day=d,utc_day=pd.Timestamp(int(b[base,0]),unit='ms').date())
        if 'signal' in row:
            j = row['offset']+1
            assert decide(prev,today[:j+1])['signal']==row['signal']
            assert decide(prev,today[:j])['state']=='waiting'
            i = base+j
            close = int(b[i,0])+BAR
            # Closed interval [decision, expiry] includes a funding boundary?
            clear = 0<(i+1)%96<48
            row.update(i=i,decision_ms=close,clear=clear,close=b[i,4])
        yield row


def pnl(side,x,y,fee,slip):
    buy,sell = (x,y) if side==1 else (y,x)
    f,s = fee/1e4,slip/1e4
    return (sell*(1-s)*(1-f)-buy*(1+s)*(1+f))/x*1e4


def settle(b,calls):
    for r in calls:
        if 'signal' not in r:
            continue
        i = r['i']
        for lag in (0,1,2):
            for policy in POLICIES:
                side = dict(response=r['signal'],follow=r['breach'],fade=-r['breach'],first=r['breach'])[policy]
                entry,exit_ = i+1+lag-int(policy=='first'),i+48
                x,y = b[entry,1],b[exit_,4]
                valid = b[entry,5]>0 and b[exit_,5]>0
                yield dict(day=r['day'],state=r['state'],clear=r['clear'],policy=policy,
                           delay=lag*5,side=side,entry_ms=int(b[entry,0]),expiry_ms=int(b[exit_,0])+BAR,
                           entry=x,exit=y,valid=valid,correct=int(side*(y-x)>0) if valid else np.nan,
                           **{f'bp{f+s}':pnl(side,x,y,f,s) if valid else np.nan for f,s in COSTS})


def summaries(table):
    for (policy,delay),part in table.groupby(['policy','delay']):
        for label,rows in [('all',part),('clear',part[part.clear])]:
            for group,g in [('total',rows),('held',rows[rows.state=='held']),
                            ('returned',rows[rows.state=='returned']),('long',rows[rows.side==1]),
                            ('short',rows[rows.side==-1])]:
                valid = g[g.valid]
                net = valid.bp7
                yield dict(policy=policy,delay=delay,period=label,group=group,
                    n=len(valid),unsettled=len(g)-len(valid),accuracy=valid.correct.mean(),
                    gross=valid.bp0.mean(),net=net.mean(),stress=valid.bp15.mean(),
                    worst=net.min(),ex_best=net.sort_values().iloc[:-1].mean())


def tests(table):
    data = table[(table.delay==5)&table.clear&table.valid].pivot(index='day',columns='policy',values='bp7')
    n = YEAR-2
    data = data.reindex(range(1,n+1))
    values = data.response
    rng = np.random.default_rng(191201)
    starts = rng.integers(0,n,(10000,(n+6)//7))
    blocks = ((starts[:,:,None]+np.arange(7))%n).reshape(10000,-1)[:,:n]
    count = values.notna().to_numpy()[blocks].sum(axis=1)
    for control in ['flat','follow','fade']:
        diff = values if control=='flat' else values-data[control]
        assert diff.count()==values.count()
        draws = diff.fillna(0).to_numpy()[blocks].sum(axis=1)
        boot = draws[count>0]/count[count>0]
        a = .05/24
        lo,hi = np.quantile(boot,[a,1-a]) if len(boot) else (np.nan,np.nan)
        yield dict(control=control,n=diff.count(),delta=diff.mean(),lo=lo,hi=hi,valid=len(boot),
                   passed=diff.count()>=60 and len(boot)>=9900 and lo>0)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Use assertions and a fresh destination')
    tables = {name:[] for name in ('days','ledger','summary','tests')}
    for venue,start,b in tapes():
        calls = list(decisions(b))
        ledger = pd.DataFrame(settle(b,calls))
        assert len(calls)==363 and len(ledger)==12*sum('signal' in r for r in calls)
        for name,frame in [('days',pd.DataFrame(calls)),('ledger',ledger),
                           ('summary',pd.DataFrame(summaries(ledger))),('tests',pd.DataFrame(tests(ledger)))]:
            tables[name].append(frame.assign(venue=venue,start=start))
    out.mkdir(parents=True)
    for name,parts in tables.items():
        pd.concat(parts,ignore_index=True).to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    main(parser.parse_args().output)
