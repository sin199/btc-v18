"""Independently re-evaluate archived OKX C1 ranks with decimal arithmetic, for signed slots only."""
from decimal import Decimal as D, ROUND_HALF_EVEN, localcontext
from hashlib import sha256
import json
from pathlib import Path

from field_audit import T, TERMS, load, require, sign

HERE = Path(__file__).resolve().parent
WEIGHTS = 'c388568d3921971456fe9977cc14cc0ace9679a8cd436ae8413237a98a1aa77b'


def clipped(x, m):
    return max(D(-m), min(D(m), x))


def vector(tape, t, names):
    """Form each trailing interval separately in calendar order, without future prices."""
    day = [tape[t+i*T] for i in range(-288, 1)]
    close = day[-1][0]
    delta = [b[0]-a[0] for a,b in zip(day, day[1:])]
    average = sum(b[3] for b in day[1:])/288
    typical = max(D(1),sum(x*x for x in delta)/288).sqrt()
    features = {}
    for width in (1,3,6,12,24,48,96,288):
        segment = day[-width:]
        diffs = delta[-width:]
        shift = close-day[-1-width][0]
        scale = max(D(width), sum(x*x for x in diffs)).sqrt()
        top = max(b[1] for b in segment)
        bottom = min(b[2] for b in segment)
        volume = sum(b[3] for b in segment)
        size = clipped(shift/scale,4)
        position = (close*2-top-bottom)/max(D(1),top-bottom)
        distance = sum((close*4-2*c-h-l)*v for c,h,l,v in segment)/(4*volume*scale)
        gap = clipped(distance,4)
        efficiency = shift/max(D(1),sum(map(abs,diffs)))
        suffix = str(width)
        features.update({'move'+suffix:size, 'loc'+suffix:position,
                         'dist'+suffix:gap, 'eff'+suffix:efficiency})
        if width <= 48:
            activity = clipped((volume/(width*average)).ln(),3)
            risk = clipped((scale/(D(width).sqrt()*typical)).ln(),3)
            exp = (gap*2).exp()
            features.update({'vol'+suffix:size*activity, 'risk'+suffix:size*risk,
                             'edge'+suffix:position**3, 'stretch'+suffix:gap*abs(gap),
                             'flow'+suffix:size*abs(efficiency),
                             'wick'+suffix:(position-efficiency)*activity,
                             'impact'+suffix:(exp-1)/(exp+1)*(risk-activity)})
    require(len(names)==len(features)==74 and set(names)==set(features),'feature schema')
    return [features[key].quantize(D('.000001'), rounding=ROUND_HALF_EVEN) for key in names]


def check(rows, bars, source=None):
    raw = (HERE/'weights/okx.json').read_bytes()
    require(sha256(raw).hexdigest()==WEIGHTS,'wrong C1 coefficients')
    weights = json.loads(raw,parse_float=D)
    require(tuple(weights['horizons'])==TERMS and weights['gate']=='p98','wrong C1 gate')
    with localcontext() as ctx:
        ctx.prec = 40
        tape = {}
        for t,o,h,l,c,v in bars:
            require(t not in tape and t%T==0 and h>=max(o,c)>=min(o,c)>=l>0 and v>0,
                    'invalid OHLCV')
            tape[t] = tuple(D(str(x)).ln()*10000 for x in (c,h,l)) + (D(str(v)),)
        tested = 0
        nearest = None
        greatest = D(0)
        for row in rows:
            if row.get('missing'):
                continue
            t = row['t']
            require(t>weights['trained_through'] and len(row['calls'])==3,'wrong sample')
            features = vector(tape, t, weights['features'])
            if source:
                original = load(source/'stream'/'issues'/f'{t}.json.gz')
                require(original['issued']==row['issued'] and original['bars'][-1][0]==t,'wrong issue')
                signed = original['decision']['c1']
            for j, call in enumerate(row['calls']):
                coef, cuts = weights['coef'][j], weights['cuts'][j]
                score = sum(z*w for z,w in zip(features,coef,strict=True))
                level = sum(abs(score)>=x for x in cuts)
                require((TERMS[j],sign(score),level)==(call['h'],call['c1'],call['level']),
                        f'archived C1 rank changed at {t} for {TERMS[j]}')
                if source:
                    error = abs(D(str(signed['scores'][j]))-score)
                    require(error<D('0.000000000001') and signed['levels'][j]==level,
                            f'score mismatch at {t} for {TERMS[j]}')
                    greatest = max(greatest,error)
                if j==0:
                    candidate = (abs(abs(score)-cuts[-1]),t,score,cuts[-1])
                    nearest = min(nearest,candidate) if nearest else candidate
                tested += 1
    return tested, nearest, greatest if source else None
