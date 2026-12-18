"""Diagnostic only: admit archived Clock calls against cumulative baseline count."""
import argparse
from pathlib import Path
import subprocess
from clock03 import HERE, pd, np, N, LO, tapes, universe, match, metrics, settle


def limit(rv,clock):
    balance = 0
    accepted = {}
    for i in sorted(rv.keys()|clock.keys()):
        balance += int(i in rv)
        if balance and i in clock:
            accepted[i] = clock[i]
            balance -= 1
    assert np.all(np.sort(list(accepted))>=np.sort(list(rv))[:len(accepted)])
    return accepted


def early(frame):
    return set(frame.loc[frame.lead_s>=615,'e'])


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use assertions and a new destination')
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=HERE,check=True)
    book = pd.read_csv(HERE/'results/ledger.csv')
    summaries,calls,examples = [],[],[]
    for k,start,b in tapes():
        part = book[(book.venue==k)&(book.start==start)&(book.delay_min==5)]
        rv,clock = [dict(zip(g.i,g.side)) for g in (part[part.policy==p] for p in ('RV','Clock'))]
        keep = limit(rv,clock)
        meta = dict(venue=k,start=start)
        paid = settle(b,keep)
        paid = paid[paid.delay_min==5]
        calls.append(paid.assign(**meta))
        pool = universe(b,LO,N)
        for signed in (False,True):
            baseline = match(pool,rv,signed)
            m = match(pool,keep,signed)
            r = metrics(m,len(keep),15)
            summary = dict(**meta,signed=signed,rv_n=len(rv),dropped=len(clock)-len(keep),
                           unused=len(rv)-len(keep),rv_early=len(early(baseline)),
                           shared=len(early(m)&early(baseline)),**r)
            for s,group in [(0,'all'),(1,'long'),(-1,'short')]:
                x = paid if s==0 else paid[paid.side==s]
                summary.update({group+'_n':len(x),group+'_net':x.bp7.mean(),group+'_acc':x.correct.mean()})
            summaries.append(summary)
            for e in sorted(early(baseline)|early(m)):
                j = m.loc[m.e==e].iloc[0]
                examples.append(dict(**meta,signed=signed,e=e,side=j.side,
                    close_utc=pd.Timestamp(int(b[e,0])+300000,unit='ms'),
                    rv=e in early(baseline),limited=e in early(m)))
    dest.mkdir(parents=True)
    pd.DataFrame(summaries).to_csv(dest/'summary.csv',index=False)
    pd.concat(calls).to_csv(dest/'calls.csv',index=False)
    pd.DataFrame(examples).to_csv(dest/'paired.csv',index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
