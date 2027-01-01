"""Compute closed-bar features and match G2 and T9 votes before scoring."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'t9'))
from prepare import load, scan, base_votes, fit_base, HORIZONS, D, STEP, np, pd
from predict import CAL, END

KEY = ['period','venue','t','h']


def features():
    frozen = pd.read_csv(HERE.parent/'t9'/'locked.csv.gz')
    for v in ('bn','okx'):
        for period in ('90d','recent','extra','fresh'):
            if period == 'fresh':
                b = pd.read_csv(HERE/'inputs'/f'{v}-merged-5m.csv.gz',float_precision='round_trip')
                first, last, prefix = 1798770900000,1798784700000,13
            else:
                b = load(v,period)
                sample = frozen[(frozen.period==period)&(frozen.venue==v)]
                first, last = sample.t.min(), sample.t.max()
                prefix = 0 if period=='recent' else 12
            start = b.t.searchsorted(first)-D-prefix
            assert start>=0
            b = b.iloc[start:b.t.searchsorted(last,side='right')].reset_index(drop=True)
            assert b.t.diff().iloc[1:].eq(STEP).all()
            g,d,edge,d6,l1,bp = base_votes(v,b,fit_base(v,CAL if period=='90d' else END))
            times = b.t.to_numpy()[D+prefix:]
            assert times[0]==first and times[-1]==last
            votes = pd.DataFrame(g[prefix:],index=times,columns=HORIZONS)
            if period=='fresh':
                _, out = scan(v,b,votes)
                shown = np.asarray(out['locked'],dtype=np.int64)[:,5::3]
            else:
                pd.testing.assert_frame_equal(sample.pivot(index='t',columns='h',values='g2'),
                                              votes,check_names=False)
                shown = sample.pivot(index='t',columns='h',values='w').to_numpy()
            idx = np.arange(D+prefix,len(b))
            c = b.close.to_numpy()
            quarter, hour = [(c[idx]/c[idx-n]-1)*1e4/bp[prefix:] for n in (3,12)]
            for i,h in enumerate(HORIZONS):
                s = g[prefix:,i]
                yield pd.DataFrame(dict(period=period,venue=v,t=times,h=h,g2=s,w=shown[:,i],
                    side=s,d1=s*edge[prefix:,i],d6=s*d6[prefix:,i],l1=np.abs(l1[prefix:,i]),
                    quarter=quarter*s,hour=hour*s))
            print(v,period,len(times),flush=True)


if __name__ == '__main__':
    rows=pd.concat(features(),ignore_index=True)
    assert not rows.duplicated(KEY).any() and len(rows)==181176+282
    rows.to_csv(sys.argv[1],index=False,float_format='%.12f',
                compression={'method':'gzip','mtime':0})
