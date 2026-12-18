"""Join W12 prices with verified taker flow. All timestamps are UTC milliseconds."""
from pathlib import Path
import subprocess
import tempfile
import sys
import hashlib

HERE = Path(__file__).resolve().parent
W12 = HERE.parent/'w12-nyopen'
sys.path.insert(0,str(W12))
from clock12 import (tape,VENUES,ROOT,W09,W10,stamp,D,F,DAY,NY,pd,np,read)

FIRST = stamp("2025-12-16")
END = stamp("2026-12-18")
BANDS = dict(early=("2022-01-01","2025-12-18"),recent=("2025-12-18","2026-12-18"),
             lab90=("2026-09-17","2026-12-16"))


def flows():
    assert __debug__
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=HERE,check=True)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)/'flow.npz'
        subprocess.run([sys.executable,'-B',str(W09/'flows.py'),str(p)],check=True)
        with np.load(p) as f:
            return {k:f[k] for k in VENUES}


def inputs(k,new):
    b = tape(k)
    n = int((FIRST-b[0,0])//F)
    np.testing.assert_allclose(b[n:],new[:,:6],atol=1e-6,rtol=0)
    assert b[-1,0]+F==END
    buy = np.full(len(b),np.nan)
    buy[n:] = new[:,6]
    if k=='bn':
        with np.load(HERE.parent/'v21-trend/inputs/candles.npz') as old:
            np.testing.assert_allclose(b[:n,1:],old['perp'][:,:5],rtol=0,atol=1e-6)
            buy[:n] = old['perp'][:,5]
    assert (np.isnan(buy)|((buy>=0)&(buy<=b[:,5]+1e-9))).all()
    return b,buy


def funding(k,b):
    parts = [read(ROOT/'codex-b/data'/(k+'-funding.csv'))]
    if k=='bn':
        earlier = read(HERE.parent/'v21-trend/inputs/funding.csv').rename(columns={'t':'ts_ms'})
        parts.append(earlier[earlier.ts_ms<parts[0].ts_ms.min()])
    for path in [ROOT/'codex-b/versions/last-funding.csv',
                 HERE.parent/'v19-window/inputs/settlements.csv',
                 HERE.parent/'w03-abstain/inputs/settlements.csv']:
        f = read(path)
        parts.append(f[f.venue==k])
    table = pd.concat(parts,ignore_index=True)
    step = 8*3600000
    t = (table.ts_ms+1000)//step*step
    assert (abs(t-table.ts_ms)<=1000).all() and t.is_unique
    missing = table.mark.isna()
    # Prefer the last completed mark price, then the prior trade candle for old BTCUSDT.
    index = ((t-int(b[0,0]))//F-1).to_numpy(int)
    ref = b[index,4]
    file,width = ('binance.bin',10) if k=='bn' else ('okx.bin',9)
    marks = np.fromfile(ROOT/file,'<f8').reshape(-1,width)[:,-1]
    j = ((t-FIRST)//F-1).to_numpy(int)
    good = (j>=0)&(j<len(marks))
    ref[good] = marks[j[good]]
    table['fallback'] = np.where(missing,np.where(good,'mark_close','trade_close'),'reported')
    table['mark'] = table.mark.fillna(pd.Series(ref))
    assert np.isfinite(table[['rate','mark']]).all().all()
    return table.set_index(t)[['rate','mark','fallback']].sort_index()


def oi(k,ts):
    table = read(HERE.parent/'w02-liquidity/inputs/oi.csv')
    at = table.ts_ms.to_numpy()+(1 if k=='bn' else 49)*F
    qty = table[k+'_btc'].to_numpy()
    if k=='okx':
        qty = np.where(table.okx_ok,qty,np.nan)
    np.testing.assert_array_equal(np.diff(at),48*F)
    j = np.searchsorted(at,ts,side='right')-1
    mask = (j>=1)&(ts<at[j]+48*F)
    assert (at[j[mask]]<=ts[mask]).all()
    return np.where(mask,at[j],np.nan),np.where(mask,qty[j]/qty[j-1]-1,np.nan)


def periods(k,b):
    for name,(a,z) in BANDS.items():
        if name=='early' and k!='bn':
            continue
        lo,hi = ((stamp(x)-int(b[0,0]))//F for x in (a,z))
        assert lo>D and hi<=len(b)
        yield name,lo,hi


def flow_sha(x):
    return hashlib.sha256(x.astype('<f8').tobytes()).hexdigest()
