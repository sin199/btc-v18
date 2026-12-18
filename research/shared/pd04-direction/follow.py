"""One extra bar of observation, keeping the original expiry."""
from pathlib import Path
import argparse
import subprocess
from direction import HERE, tapes, np, pd, LO, N, D, universe, match, metrics
from audit09 import net


def test(frame):
    a = frame.pivot(index='i',columns='rule',values='correct')
    assert a.notna().all().all()
    days = a.index.to_numpy()//D-95
    raw = np.random.default_rng(191205).integers(0,270,(10000,39))
    ix = ((raw[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    n = np.bincount(days,minlength=270)[ix].sum(1)
    for label,y in [('chance',a.response-.5),('stale',a.response-a.stale)]:
        sums = np.bincount(days,weights=y,minlength=270)[ix].sum(1)
        vals = sums[n>0]/n[n>0]
        low,high = np.quantile(vals,[.003125,.996875])
        yield dict(control=label,delta=y.mean(),lo=low,hi=high,valid=len(vals),passed=low>0 and len(vals)>=9900)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Enable assertions and choose a new folder')
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=HERE,check=True)
    data = pd.read_csv(HERE/'results/signals.csv')
    sums,events,calls,tests,overlap = [],[],[],[],[]
    for venue,start,b in tapes():
        meta = dict(venue=venue,start=start)
        times = data[(data.venue==venue)&(data.start==start)]
        i = times.i.to_numpy()
        assert (b[i+1,5]>0).all() and (b[i+3,5]>0).all() and (b[i+12,5]>0).all()
        assert i.max()+13<N
        old = times.original.to_numpy()
        pred = times.ridge.to_numpy()
        s = np.sign(b[i+1,4]-b[i,4])
        response = np.where(s==0,old,s).astype(int)
        pool = universe(b,LO,N)
        allsets,parts = {},[]
        for rule,delay,side in [('original',0,old),('ridge',0,pred),('reverse',0,-old),
                                ('stale',1,old),('late_ridge',1,pred),('late_reverse',1,-old),
                                ('response',1,response)]:
            j = i+delay
            send = dict(zip(j,side))
            x,y = b[j+2,1],b[i+12,4]
            ledger = pd.DataFrame(dict(i=i,issued=j,issued_ms=b[j,0].astype('int64')+300000,
                side=side,entry=x,exit=y,correct=(side*(y-x)>0).astype(int),net=net(x,y,side),
                gross=net(x,y,side,0,0),stress=net(x,y,side,10,5),rule=rule,**meta))
            m = match(pool,send,True)
            m['i'] = pd.to_numeric(m.i)
            times_only = match(pool,send,False)
            info = metrics(m,len(j),15)
            allsets[rule] = set(m.loc[m.lead_s>=615,'e'])
            allsets['timing'+str(delay)] = set(times_only.loc[times_only.lead_s>=615,'e'])
            events.append(m.assign(**meta,rule=rule))
            parts.append(ledger)
            sums.append(dict(**meta,rule=rule,**info,independent_of_side=len(allsets['timing'+str(delay)]),
                next_day=((i//D)!=(j//D)).sum(),acc=ledger.correct.mean(),
                gross=ledger.gross.mean(),net=ledger.net.mean(),stress=ledger.stress.mean(),
                long_n=(side==1).sum(),long_acc=ledger.loc[side==1,'correct'].mean(),
                short_n=(side==-1).sum(),short_acc=ledger.loc[side==-1,'correct'].mean()))
        for x,y in [('reverse','ridge'),('original','ridge'),('original','response'),('stale','response'),
                    ('timing0','timing1')]:
            a,h = allsets[x],allsets[y]
            overlap.append(dict(**meta,before=x,after=y,lost=len(a-h),kept=len(a&h),added=len(h-a)))
        ledger = pd.concat(parts)
        calls.append(ledger)
        tests.extend(dict(**meta,**t) for t in test(ledger))
    out.mkdir(parents=True)
    for name,df in [('summary',pd.DataFrame(sums)),('overlap',pd.DataFrame(overlap)),
                    ('events',pd.concat(events)),('ledger',pd.concat(calls)),('tests',pd.DataFrame(tests))]:
        df.to_csv(out/(name+'.csv'),index=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dest',type=Path)
    main(parser.parse_args().dest)
