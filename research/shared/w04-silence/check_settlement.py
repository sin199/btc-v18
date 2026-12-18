"""Test the outcome decoder on already closed paths. Optional single public cross-check."""
import argparse
import time
from audit import ind
from signals import np,bars,F,D,inputs_check
from settle import COLUMNS,fetch,VENUES,outcomes


def run(public):
    inputs_check()
    start = int(bars('bn')[-D+11,0])
    if public:
        data,meta = fetch(start)
        assert min(meta.values())>=start+12*F
    try:
        fetch(int(time.time()*1000)+F)
    except RuntimeError as exc:
        assert 'Not due' in str(exc)
    else:
        raise AssertionError('Should reject pre-expiry paths')
    for k in VENUES:
        b = bars(k)
        ix = int(np.flatnonzero(b[:,0]==start)[0])
        if public:
            np.testing.assert_allclose(data.loc[data.venue==k,COLUMNS],b[ix:ix+12],atol=1e-7,rtol=0)
        raw = dict(ind.events(b))
        for i in range(len(b)-7*D,len(b)-12):
            r = outcomes(b[i-60:i+13],60)
            events = [raw[j] for j in range(i+2,i+13) if j in raw]
            assert r['event']==bool(events)
            for side,col in ((1,'earlyL'),(-1,'earlyS')):
                assert r[col]==any(i in ok and first-i>=2 and s==side for s,first,*_,ok in events)
        print(k,7*D-12,'historical outcomes checked, public cross-check:',public)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--public',action='store_true',help='Check 2026-12-17 00:55 to 01:55 UTC against public candles')
    run(parser.parse_args().public)
