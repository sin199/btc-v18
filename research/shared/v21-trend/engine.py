"""Causal V16 entry and exit reconstruction. All timestamps are UTC milliseconds."""
from dataclasses import dataclass
import numpy as np
import pandas as pd

from collect import H, F, HERE, END, FROM, FIRST

D = 24*H
Q = H//4


def tape(anchor):
    with np.load(HERE/"inputs/candles.npz") as data:
        if anchor:
            x = np.fromfile(HERE/"../../binance.bin",dtype="<f8").reshape(-1,10)
            np.testing.assert_array_equal(x[:,0],END+np.arange(len(x))*F)
            return END, END+800*H, x[:,[1,2,3,4,5,7]], data["anchor"]
        return FROM, FIRST, data["perp"], data["spot"]


def resample(raw,n):
    x = raw.reshape(-1,n,6)
    return np.column_stack((x[:,0,0],x[:,:,1].max(1),x[:,:,2].min(1),x[:,-1,3]))


def ema(a,n):
    v = sum(a[:n])/n
    for r in a[n:]:
        v += (r-v)*2/(n+1)
    return v


def band(c):
    mid = sum(c)/20
    return mid, 2*(sum((v-mid)**2 for v in c)/20)**.5


@dataclass(frozen=True)
class Context:
    sign: int
    strength: float
    strong: int
    expands: bool
    atr: float
    mult: float
    fast: float


def features(bars, i):
    if i<199:
        return None
    window = bars[max(i-299,0):i+1]
    y = [r[3] for r in window]
    f,m,l = [ema(y,n) for n in (20,50,200)]
    s = 1 if y[-1]>f>m>l else -1 if y[-1]<f<m<l else 0
    tr = up = down = adx = 0.
    history = []
    for j in range(1,len(window)):
        _,high,low,_ = window[j]
        _,ph,pl,close = window[j-1]
        factor = 1 if j<=14 else 13/14
        u,d = high-ph, pl-low
        tr = tr*factor+max(high,close)-min(low,close)
        up = up*factor+(u if u>0 and u>d else 0)
        down = down*factor+(d if d>0 and d>u else 0)
        if j<14:
            continue
        history.append(tr/14)
        p,n = (100*up/tr,100*down/tr) if tr else (0,0)
        dx = 100*abs(p-n)/(p+n) if p+n else 0
        adx += (dx if j<=27 else dx-adx)/14
    strong = s if adx>25 and s*(p-n)>0 else 0
    mid,w = band(y[-20:])
    old,w0 = band(y[-23:-3])
    mult = 3 if history[-1] > 1.25*sum(history[-51:-1])/50 else 2.5
    return Context(1 if y[-1]>f else -1 if y[-1]<f else 0,adx,strong,
                   w>w0 and s*(mid-old)>0,history[-1],mult,f)


def flow(values):
    return sum((2*buy-v) for v,buy in values) if all(v>0 for v,_ in values) else np.nan


def frames(raw,spot,origin,start):
    """Construct information available by each completed quarter, before outcomes."""
    q = resample(raw,3).tolist()
    hour = resample(raw,12)[:,3].tolist()
    four = resample(raw,48).tolist()
    day = resample(raw,288).tolist()
    perp = raw[:,4:].reshape(-1,12,2).sum(axis=1).tolist()
    assert len(spot)==len(hour)
    spot = spot.tolist()
    initial = (start-origin)//Q
    a = features(four,initial//16-2)
    for j in range(initial,len(q)+1):
        t = origin+j*Q
        o,_,_,c = q[j-1]
        blocked = False
        if j==initial or j%16==0:
            prev,a = a,features(four,j//16-1)
            blocked = j%16==0 and (a.strength<20 or not prev or not a.sign or a.sign!=prev.sign)
        if j==initial or j%96==0:
            d = features(day,j//96-1)
            daily = d.strong if d else 0
        if j==initial or j%4==0:
            k = j//4
            h = hour[k-1]
            mean = ema(hour[k-100:k],20)
            v1,v2 = flow(spot[k-4:k]),flow(perp[k-4:k])
        s = a.strong
        why = ""
        if (s and not blocked and a.expands and daily!=-s and s*(h-mean)>0 and s*(c-o)>0):
            past = q[j-9:j-1]
            if (c>max(b[1] for b in past) if s>0 else c<min(b[2] for b in past)):
                why = "break"
            elif s*(c-mean)>0 and (q[j-1][2]<=mean if s>0 else q[j-1][1]>=mean):
                why = "retest"
        yield t,c,a,blocked,daily,why,v1,v2


def tighten(s,c,a):
    return s*int(np.floor(s*(c-s*a.atr*a.mult)*10))/10


def decisions(stream, require_flow=True):
    rows, changes = [], []
    live = None
    for t,c,a,blocked,daily,why,spot,perp in stream:
        if live is None:
            s = a.strong
            if not why or (require_flow and not (s*spot>0 and s*perp>0)):
                continue
            duration = 10 if daily==s else 3
            stop = tighten(s,c,a)
            peak = c
            live = dict(t=t,s=s,price=c,days=duration,initial=stop,trigger=why,
                        spot=spot,perp=perp,atr=a.atr,adx=a.strength,daily=daily)
            continue
        reason = ("stop" if s*(c-stop)<=0 else "weak" if a.strength<20 else
                  "ema" if blocked or s*a.sign<=0 else "due" if t>=live["t"]+duration*D else "")
        if reason:
            rows.append(dict(**live,end=t,out=reason,stop=stop))
            live = None
        else:
            peak = s*max(s*peak,s*c)
            new = tighten(s,peak,a)
            if s*(new-stop)>0:
                stop = new
                changes.append(dict(t=live["t"],s=s,at=t,peak=peak,stop=stop))
    if live is not None:
        rows.append(dict(**live,end=t,out="pending",stop=stop))
    return rows,changes
