"""V23 supervised, common clock. Everything above the label module is usable at T."""
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[2]
STEP, D, H, HISTORY = 300_000, 288, 12, 288
START = 1765843200000
TRAIN, CAL, END = 215*D, 275*D, 365*D
SIDES = (1, -1)
SYMBOL = {'bn': 'BTCUSDT', 'okx': 'BTC-USDT-SWAP'}
COLS = ['t','open','high','low','close','volume']
RULE = dict(step_ms=STEP, warmup=HISTORY, deadline_bars=H, lead_min_bars=3,
            direction_bp=35, target_bp=45, stop_min_bp=15, stop_max_bp=45,
            deviation_bp=15, wait_bars=1, budget=3, spacing_bars=6,
            quantile=.98, day='UTC candle open', clock='T=closed_at_ms; entry=T+5m; end=T+60m')
EPS = 1e-8


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                               separators=(',', ':'))+'\n')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def archive(venue, n):
    name, width = {'bn':('binance.bin',10), 'okx':('okx.bin',9)}[venue]
    raw = np.fromfile(BASE/name, '<f8', count=n*width).reshape(n,width)
    if not np.array_equal(raw[:,0], START+np.arange(n)*STEP):
        raise ValueError('archive clock')
    b = pd.DataFrame(raw[:,:6], columns=COLS)
    b['t'] = b.t.astype('int64')+STEP
    validate(b)
    return b


def validate(b):
    if not b.index.equals(pd.RangeIndex(len(b))) or len(b)<HISTORY+1:
        raise ValueError('insufficient contiguous history')
    if (not np.isfinite(b[COLS].to_numpy()).all() or b.t.iloc[0]%STEP or
        not b.t.diff().iloc[1:].eq(STEP).all() or
        (b.low<=0).any() or (b.volume<=0).any() or
        (b.low>b[['close','open']].min(axis=1)).any() or
        (b.high<b[['close','open']].max(axis=1)).any()):
        raise ValueError('invalid bar, gap, duplicate or non-positive volume')


def features(b):
    validate(b)
    c,h,l,v = b.close,b.high,b.low,b.volume
    ret = np.log(c).diff()*1e4
    mean = v.rolling(288).mean()
    width = (h-l).clip(lower=1e-8)
    f = {'body':(c-b.open)/width, 'upper':(h-b[['open','close']].max(axis=1))/width,
         'lower':(b[['open','close']].min(axis=1)-l)/width,
         'up_gap':(h.rolling(3).max()/c-1)*1e4, 'down_gap':(1-l.rolling(3).min()/c)*1e4,
         'vol_change':np.log(v/v.shift(1))}
    for n in (1,3,6,12,36,72,288):
        top, bottom = h.rolling(n).max(), l.rolling(n).min()
        f[f'ret{n}'] = (c/c.shift(n)-1)*1e4
        f[f'range{n}'] = (top-bottom)/c*1e4
        f[f'loc{n}'] = (2*c-top-bottom)/(top-bottom).clip(lower=1e-8)
        f[f'rms{n}'] = np.sqrt(ret.pow(2).rolling(n).mean().clip(lower=0))
        f[f'eff{n}'] = ret.rolling(n).sum()/ret.abs().rolling(n).sum().clip(lower=1e-8)
        if n<288:
            f[f'volume{n}'] = np.log(v.rolling(n).mean()/mean)
    for period, label in [(D,'day'),(7*D,'week')]:
        phase = (b.t//STEP % period)*2*np.pi/period
        f[label+'_sin'], f[label+'_cos'] = np.sin(phase), np.cos(phase)
    x = pd.DataFrame(f).round(6)
    if not np.isfinite(x.iloc[HISTORY:].values).all():
        raise ValueError('missing feature')
    return x


def stop_price(b, s):
    # The same clipped structural level is used for planning and future labels.
    edge = b.low.rolling(3).min() if s==1 else b.high.rolling(3).max()
    risk = (s*(1-edge/b.close)*1e4).clip(15,45)
    return b.close*(1-s*risk/1e4)


def plan(c, stop, s):
    lo,hi = c*(1-.0015),c*(1+.0015)
    return dict(side=int(s), reference=float(c), stop=float(stop),
                lower=float(max(lo,stop) if s==1 else lo),
                upper=float(min(hi,stop) if s==-1 else hi),
                lower_open=bool(s==1 and abs(stop-lo)<=EPS),
                upper_open=bool(s==-1 and abs(stop-hi)<=EPS))


def baseline(b):
    x = (b.close.pct_change(12,fill_method=None).to_numpy())*1e4
    return np.maximum(np.column_stack([x,-x]),0.)


def select(scores, cuts, times):
    """Score columns are long, short. A rejection never refunds a signal slot."""
    ratio = scores / np.array(cuts)
    if not np.isfinite(ratio).all() or np.min(cuts)<=0:
        raise ValueError('invalid score or threshold')
    side = np.sign(ratio[:,0]-ratio[:,1]).astype(int)
    side[ratio.max(axis=1)<1] = 0
    sent = np.zeros_like(side)
    reason = np.full(len(side),'below_or_tie',dtype=object)
    day,used,last = -1,0,-6
    for i in np.flatnonzero(side):
        d = (int(times[i])-STEP)//(D*STEP)
        if d != day:
            day, used = d, 0
        if i-last < 6:
            reason[i] = 'cooldown'
        elif used >= 3:
            reason[i] = 'quota'
        else:
            reason[i],sent[i] = 'sent',side[i]
            last,used = i,used+1
    return sent,reason


def probability(head, x):
    """Portable numeric tree/linear inference. No pickle or fitting at prediction."""
    if 'coef' in head:
        z = (x-head['mean']) / head['scale']
        raw = z @ np.asarray(head['coef']).T + head['bias']
    else:
        raw = np.tile(head['bias'], (len(x),1))
        for k, trees in enumerate(head['trees']):
            for nodes in trees:
                a = np.asarray(nodes)
                idx = np.zeros(len(x),dtype=int)
                for _ in range(3):
                    j = a[idx,0].astype(int)
                    idx = np.where(x[np.arange(len(x)),j]<=a[idx,1],
                                   a[idx,2],a[idx,3]).astype(int)
                raw[:,k] += a[idx,4]
    if raw.shape[1]==1:
        raw = np.column_stack([np.zeros(len(x)),raw[:,0]])
    p = np.exp(raw-raw.max(axis=1,keepdims=True))
    return p/p.sum(axis=1,keepdims=True)


def scores(model,x):
    heads = model['heads']
    p = probability(heads['direction'],x)  # sklearn order -1, 0, 1
    q = np.column_stack([probability(heads[str(s)],x)[:,1] for s in SIDES])
    return p[:,[2,0]]*q,p,q
