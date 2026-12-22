"""Build the quote and cost ledger. Fit a one-feature gate on strictly matured observations."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'labels-test'))
from fit_labels import LEAD, GROUPS, D, H, STEP, GZIP, market, np, pd, read, pin as previous
from forecast import MINUTE, START, WAVE
from settlement import settlement

KEY = ['venue','year','j','t']
SLOT = 8*60*MINUTE
DAY = D*STEP
LAGS = (1,2,3,5)


def pin(*stages):
    previous('PREDICTIONS','RESULTS','FIT-AUDIT','SCORING')
    for stage in ('INPUTS', *stages):
        subprocess.run(['sha256sum','--quiet','-c',stage+'.sha256'],cwd=HERE,check=True)


def marked_funding(venue, year, bars, issued):
    if year >= 2024:
        return settlement(venue,bars)
    raw = read(HERE.parent/'timing/data/funding.csv')
    events = raw[raw.venue.eq(venue) & raw.stamp.between(bars.t.iat[0],bars.t.iat[-1])]
    unusual = abs(events.time_ms-events.stamp).gt(1000)
    for row in events[unusual].itertuples():
        assert not issued.t.between(min(row.stamp,row.time_ms)-H*STEP,max(row.stamp,row.time_ms)).any()
    normal = events[~unusual].set_index('stamp').rate
    return (bars.set_index('t').close.loc[normal.index]*normal).to_dict()


def ledger(venue, year, calls):
    bars,ticks,valid,_ = market(venue,year)
    q = calls[(calls.venue==venue) & (calls.year==year)][KEY+['dual','hour','week']].copy()
    q = q.sort_values('j').reset_index(drop=True)
    np.testing.assert_array_equal(q.t,bars.t.values[q.j])
    np.testing.assert_array_equal(q.week,(q.j-START)//(7*D))
    assert q.j.is_unique and valid[q.j].all()
    q['test'] = q.j >= START+60*D
    q['exit_ms'] = q.t+60*MINUTE
    anchor = (q.j.values+1)*5
    close = ticks[anchor-1,3].astype(np.int64)
    final = ticks[anchor+59,3].astype(np.int64)
    q['ref'], q['end'] = close,final
    funding = marked_funding(venue,year,bars,q)
    for lag in LAGS:
        quote = ticks[anchor+lag,0].astype(np.int64)
        enters = q.t+lag*MINUTE
        cash = np.asarray([sum(funding[u] for u in range((t//SLOT+1)*SLOT,e+1,SLOT))
                           for t,e in zip(enters,q.exit_ms,strict=True)])
        move = (quote-close)*q.dual
        q[f'open{lag}'] = quote
        q[f'drift{lag}'] = move*10000/close
        q[f'bucket{lag}'] = np.where(move*10000 > 5*close,'chase',
                                    np.where(move*10000 < -5*close,'adverse','near'))
        q[f'gross{lag}'] = (final-quote)*10000/quote
        q[f'fund{lag}'] = cash*10000**2/quote
        for fee,key in [(7,'fee'),(15,'cost')]:
            q[f'{key}{lag}'] = fee*(1+final/quote)
        q[f'net{lag}'] = q.dual*(q[f'gross{lag}']-q[f'fund{lag}'])-q[f'fee{lag}']
    return q


def decisions(frame):
    q = frame.loc[frame.test,KEY+['dual','week']].copy()
    for lag in (1,2):
        buckets = frame[f'bucket{lag}'].to_numpy()
        r = frame[f'net{lag}'].to_numpy()
        stamps = frame.t.to_numpy()
        ends = frame.exit_ms.to_numpy()
        votes = frame.dual.to_numpy()
        q[f'bucket{lag}'] = frame.loc[q.index,f'bucket{lag}']
        q[f'cap{lag}'] = q[f'bucket{lag}'] != 'chase'
        count, ngroup, means, learned = [], [], [], []
        for i in q.index:
            left = np.searchsorted(stamps,stamps[i]-60*DAY,side='left')
            right = np.searchsorted(ends,stamps[i],side='left')
            assert right <= i
            pool = np.flatnonzero(votes[left:right]==votes[i])+left
            chosen = pool[buckets[pool]==buckets[i]]
            score = (r[chosen].sum()+20*r[pool].mean())/(len(chosen)+20) if len(pool) else np.nan
            count.append(len(pool))
            ngroup.append(len(chosen))
            means.append(score)
            learned.append(len(chosen)>=15 and score>0)
        q[f'history{lag}'] = count
        q[f'group{lag}'] = ngroup
        q[f'expected{lag}'] = means
        q[f'learn{lag}'] = learned
    return q


def generate(out):
    pin()
    calls = read(HERE.parent/'labels-test/results/issues.csv.gz')
    assert len(calls)==6087
    records = []
    for venue,year in GROUPS:
        q = ledger(venue,year,calls)
        action = decisions(q)
        records.append(action)
        print(venue,year,len(q),len(action),'test alerts',flush=True)
    pd.concat(records,ignore_index=True).to_csv(out,index=False,compression=GZIP)


if __name__=='__main__':
    generate(Path(sys.argv[1]))
