"""Cross-check the two sealed abstentions against 60 public minutes and price differences."""
import argparse
import json
from pathlib import Path
import subprocess
import time

from signals import HERE,np,pd,F,bars,inputs_check
from shadow import get,BN,OK,PAIR
from settle import read,COLUMNS
from audit import ind


def minute_data(k,start,end):
    if time.time()*1000<end:
        raise RuntimeError('Window has not ended')
    if k=='bn':
        rows = get(BN+f'klines?symbol=BTCUSDT&interval=1m&startTime={start}&endTime={end-1}&limit=60')
        assert all(int(r[6])==int(r[0])+59999 for r in rows)
        data = np.array(rows,float)[:,:6]
    else:
        rows = get(OK+f'market/history-candles?instId={PAIR}&bar=1m&after={end}&limit=60')[::-1]
        assert all(row[-1]=='1' for row in rows)
        data = np.array(rows,float)[:,[0,1,2,3,4,6]]
    return pd.DataFrame(data,columns=COLUMNS).assign(venue=k)


def verify(folder,minutes,collect):
    inputs_check()
    subprocess.run(['sha256sum','--quiet','-c','SHADOW.sha256'],cwd=HERE,check=True)
    original = HERE/'shadow'
    forecast,prefix = read(original/'forecast.csv'),read(original/'bars.csv')
    settled,five = read(folder/'settled.csv'),read(folder/'future.csv')
    clock = json.loads((original/'clock.json').read_text())
    retrieval = json.loads((folder/'retrieval.json').read_text())
    start,end = clock['cutoff_ms'],clock['expires_ms']
    assert start<clock['finished_ms']<end<=min(retrieval.values())
    if collect:
        if minutes.exists():
            raise FileExistsError(minutes)
        tape = pd.concat([minute_data(k,start,end) for k in ('bn','okx')],ignore_index=True)
    else:
        tape = read(minutes)
    assert len(tape)==120
    for r in forecast.itertuples():
        k = r.venue
        def take(z):
            return z.loc[z.venue==k,COLUMNS].to_numpy(float)
        x = take(tape).reshape(12,5,6)
        np.testing.assert_array_equal(x[:,:,0].ravel(),np.arange(start,end,60000))
        y = np.column_stack([x[:,0,0],x[:,0,1],x[:,:,2].max(1),x[:,:,3].min(1),x[:,-1,4],x[:,:,5].sum(1)])
        np.testing.assert_allclose(y,take(five),rtol=0,atol=1e-6)
        b = np.vstack([bars(k),take(prefix),y])
        assert len(b)==r.i+13 and b[r.i,0]+F==start
        events = {e:record for e,record in ind.events(b) if r.i+2<=e<=r.i+12}
        claim = settled[settled.venue==k].iloc[0]
        assert claim.action==r.Neutral==r.Split==0
        assert claim.event==bool(events)
        for side,field in [(1,'earlyL'),(-1,'earlyS')]:
            ok = any(s==side and first>=r.i+2 and r.i in eligible for s,first,*_,eligible in events.values())
            assert claim[field]==ok
        np.testing.assert_allclose(claim.move_bp,1e4*(b[-1,4]-b[r.i,4])/b[r.i,4],atol=1e-8)
        for name in ['Event','Vol','VolTree']:
            np.testing.assert_allclose(claim[name+'_loss'],(getattr(r,name)-float(bool(events)))**2)
        print(k,'PASS',len(events),'events,',claim.move_bp,'bp',flush=True)
    if collect:
        tape.to_csv(minutes,index=False,float_format='%.17g')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('minutes',type=Path)
    p.add_argument('--collect',action='store_true')
    args = p.parse_args()
    verify(args.folder,args.minutes,args.collect)
