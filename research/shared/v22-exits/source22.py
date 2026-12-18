"""Point-in-time V19 direction replay and existing W09 Clean alert decisions."""
import gzip
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent
RESEARCH = SHARED.parent
AUDIT = SHARED/'v19-simple/audit-d1'
sys.path.insert(0, str(SHARED/'w09-diagnosis'))
from grid import market, features, htf, fit, np, pd, T, F, D, N, read
from audit09 import universe, net

START, CUT, END = 2*D, 275*D, 367*D
LEFT, WARM, EXTRA = 95*D, 95*D, 26
assert T == 1765843200000 and N == 365*D and D == 288 and F == 300000


def signed(b):
    _, a = features(b)
    i = np.arange(len(b))
    x = np.column_stack([a, htf(b,i,12), htf(b,i,48)])
    # htf before one complete HTF bar is undefined, never use initialization.
    x[:5*D] = np.nan
    assert x.shape == (len(b),37) and np.isfinite(x[5*D:]).all()
    return x


def history(k):
    base, _, _, valid = market(k)
    candles = read(SHARED/'w11-expansion/inputs/earlier.csv.gz').query('venue==@k')
    older = candles[['t','o','h','l','c','v','quote']].to_numpy()[-WARM:]
    refs = read(HERE/'inputs/warm.csv.gz').query('venue==@k')
    np.testing.assert_array_equal(refs.t,T+np.arange(-WARM,D)*F)
    np.testing.assert_array_equal(refs.iloc[-D:,1:3],base[:D,-2:])
    past = np.column_stack([older,refs.iloc[:-D,1:3]])
    # Overlap by three full days. Add only the tail required for the latest exits.
    parts = []
    for kind in ['swap','idx','mark']:
        with gzip.open(AUDIT/f'inputs/{k}-{kind}.json.gz','rt') as f:
            part = np.array(json.load(f))
        np.testing.assert_array_equal(part[:,0], T+F*np.arange(END-3*D, END-3*D+len(part)))
        parts.append(part)
    extra = np.column_stack([parts[0],parts[1][:,4],parts[2][:,4]])
    np.testing.assert_array_equal(extra[:3*D],base[-3*D:])
    b = np.vstack([base,extra[3*D:3*D+EXTRA]])
    allbars = np.vstack([past,b])
    np.testing.assert_array_equal(allbars[:,0],T+np.arange(-WARM,END+EXTRA)*F)
    assert np.isfinite(allbars).all() and (allbars>0).all()
    t,o,h,l,c,v,q,idx,mark = allbars.T
    assert (h>=np.maximum(o,c)).all() and (l<=np.minimum(o,c)).all()
    assert (q/v>=l-.02).all() and (q/v<=h+.02).all()
    assert all((abs(c/x-1)<.05).all() for x in (idx,mark))
    return past,b,valid


def replay(k,past,b,valid):
    d = np.zeros(len(b),dtype=int)
    records = []
    full = np.vstack([past,b[:LEFT]])
    x0,x = signed(full),signed(b)
    for day in [2,*range(5,366,30)]:
        start = day*D
        stop = 5*D if day==2 else min(start+30*D,len(b))
        ix = np.arange(start,stop)
        # Keep W09 EMA initialization exactly for its original folds.
        price,vec,offset = (full,x0,WARM) if start<LEFT else (b,x,0)
        tr = np.arange((day-90)*D,(day-30)*D-12)
        if day==365:  # tools/export.py used the original eligibility mask for the published model.
            tr = tr[valid[tr]]
        assert tr[0]+offset>=5*D and tr[-1]+12<start-30*D
        p = fit(vec,tr+offset,ix+offset,price)
        assert np.isfinite(p).all()
        d[ix] = np.sign(p-.5).astype(int)
        records.append(dict(venue=k,day=day,start=start,end_exclusive=stop,
                            train_start=tr[0],train_n=len(tr),last_label=tr[-1]+12,
                            embargo_bars=start-tr[-1]-13,ties=sum(d[ix]==0)))
    bank = json.loads((RESEARCH.parent/'web'/f'{k}.json').read_text())
    assert bank['start']==T+N*F and bank['expires']>=T+len(b)*F
    coef = bank['price']
    score = np.clip(x[N:]/coef['rms'],-5,5)@coef['w']
    np.testing.assert_array_equal(np.sign(score),d[N:])
    known = read(AUDIT/'results/gates.csv').query('venue==@k')
    n = len(d)-N
    np.testing.assert_array_equal(pd.to_datetime(known.utc.iloc[:n],utc=True).astype('int64')//10**6,
                                  b[N:,0]+F)
    np.testing.assert_array_equal(d[N:],known.direction.iloc[:n])
    assert sum(r['end_exclusive']-r['start'] for r in records)==len(b)-START
    return d, records


def settlements(k,b):
    parts = [read(RESEARCH/f'codex-b/data/{k}-funding.csv')]
    for p in [RESEARCH/'codex-b/versions/last-funding.csv',
              SHARED/'v19-window/inputs/settlements.csv', SHARED/'w03-abstain/inputs/settlements.csv']:
        parts.append(read(p).query('venue==@k'))
    rates = pd.concat(parts,ignore_index=True)
    stamp = (rates.ts_ms+1000)//28800000*28800000
    assert stamp.is_unique and (abs(stamp-rates.ts_ms)<=1000).all()
    j = ((stamp-T)//F).to_numpy(int)
    valid = (j>0)&(j<=len(b))
    j = j[valid]
    rate = rates.rate.to_numpy()[valid]
    marks = rates.mark.to_numpy()[valid]
    cash = np.full(len(b)+1,np.nan)
    cash[j] = rate*np.where(np.isfinite(marks),marks,b[j-1,8])
    assert np.isfinite(cash[np.arange(CUT+D//3,END+1,D//3)]).all()
    return cash


def alerts(k,b):
    z = read(SHARED/'w09-diagnosis/results/calls.csv.gz')
    calls = z.query("policy=='Clean' and venue==@k and period in ['prior','main']").sort_values('i')
    j = calls.i.to_numpy(int)
    assert j.min()>=LEFT and j.max()<N and (np.diff(j)>=7).all()
    np.testing.assert_allclose(b[j+2,1],calls.entry,rtol=0,atol=1e-7)
    np.testing.assert_allclose(b[j+12,4],calls.finish,rtol=0,atol=1e-7)
    np.testing.assert_allclose(net(b[j+2,1],b[j+12,4],calls.side),calls.net_bp,rtol=0,atol=1e-7)
    return calls
