"""Describe joint errors in the frozen baseline only. No training or parameter selection."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent


def rates():
    ledger = pd.read_csv(ROOT/'results/ledger.csv.gz',
                         usecols=['period','venue','t','h','actual','g2','delay'])
    check = pd.read_csv(ROOT/'results/runs.csv')
    for venue in ('bn','okx'):
        for delay in (2,5):
            cond = "period=='90d' and venue==@venue and delay==@delay"
            f = ledger.query(cond)
            actual = f.pivot(index='t',columns='h',values='actual')
            issued = f.pivot(index='t',columns='h',values='g2')
            hits = issued*actual>0
            assert tuple(actual.columns)==(30,45,60)
            ok = actual.notna().all(axis=1)
            all_sent = issued.ne(0).all(axis=1)
            old = check.query(cond).iloc[0]
            assert sum(all_sent&ok&~hits.any(axis=1))==old.all_wrong_g2
            for side in (1,-1):
                selected = issued.eq(side).all(axis=1)
                tab = hits[selected&ok]
                wrong = int((~tab.any(axis=1)).sum())
                assert wrong==int((actual[selected&ok]*side<=0).all(axis=1).sum())
                assert np.isfinite(tab).all().all() and len(tab)>0
                yield dict(venue=venue,delay=delay,side=side,shown=int(selected.sum()),
                           scored=len(tab),missing=int((selected&~ok).sum()),
                           wrong=wrong,all_right=int(tab.all(axis=1).sum()),
                           all_wrong_pct=wrong*100/len(tab))


if __name__=='__main__':
    df=pd.DataFrame(rates())
    df.to_csv(sys.argv[1],index=False,float_format='%.6f')
    print(df.to_string(index=False))
