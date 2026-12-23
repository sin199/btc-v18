"""Frozen market and feature adapters. No reading settlement results in the prediction stage."""
import gzip,json,subprocess,sys
from pathlib import Path
from zipfile import ZipFile
from io import BytesIO

HERE = Path(__file__).resolve().parent
LEVEL = HERE.parent/'level-path'
EXTRA = [HERE.parent/tag for tag in ('receipt-extension','delay-attribution')]
sys.path.insert(0,str(LEVEL))
import lock_paths as lp
from lock_paths import old,REV,np,pd,D,H,GZIP,read
from clocks_wave import tape,markets,inputs
STEP = 300000
MIN = 60000
TAIL = 1222     # internal key for December 16-22, 2026
CASES = [(k,y) for k in ('bn','okx') for y in [2022,2023,2024,2025,2026,TAIL]]
KEYS = ['venue','year','clock','a','j','u','level','shape','reason','t']
SMALL = ['fraction','scaled','loggap']
LOCAL = ['r5','r60','r240','location','rv','share','efficiency','density']
FULL = SMALL+LOCAL+['flow','change']
SLOW = SMALL+LOCAL+['lag_flow','lag_change']
STATES = ['early','miss','hold','other']


def check(*tags):
    lp.check('FORECAST')
    for directory,tag in [(d,'DATA') for d in EXTRA]+[(HERE,t) for t in ['INPUTS',*tags]]:
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],cwd=directory,check=True)


def checked_flow():
    def archive(size):
        packs = []
        for f in sorted((EXTRA[0]/'data/raw').glob(f'BTCUSDT-{size}m-*.zip')):
            with ZipFile(f) as z:
                part = pd.read_csv(BytesIO(z.read(z.namelist()[0])),usecols=[0,5,9]).values
            packs.append(part)
        assert len(packs)==6
        js = json.loads(gzip.decompress((EXTRA[1]/f'data/raw/bn-{size}m.json.gz').read_bytes()))
        packs.append(np.array([[r[0],r[5],r[9]] for r in js],float))
        a = np.vstack(packs)
        assert np.all(np.diff(a[:,0])==size*MIN) and len(a)==7*1440//size
        return a
    one,five = archive(1),archive(5)
    np.testing.assert_array_equal(one[::5,0],five[:,0])
    chunks = one[:,1:].reshape(-1,5,2)
    bad = (chunks[:,:,0]<=0).any(1)|~np.isclose(chunks.sum(1),five[:,1:],rtol=0,atol=1e-6).all(1)
    assert ((five[:,2]>=0)&(five[:,2]<=five[:,1])).all()
    five[bad,1:] = np.nan
    return five,bad


def extension(k):
    b,m,_,_ = old.data(k,2026)
    def raw(size):
        return pd.concat([read(d/f'data/{k}-{size}m.csv.gz') for d in EXTRA],ignore_index=True)
    one,five = raw(1),raw(5)
    assert one.t.iat[0]==five.t.iat[0]==b.t.iat[-1] and len(five)==7*D and len(one)==35*D
    assert one.t.diff().dropna().eq(MIN).all() and five.t.diff().dropna().eq(STEP).all()
    cols = ['open','high','low','close']
    add = np.rint(one[cols].values*10000).astype('int64')
    blocks = add.reshape(-1,5,4)
    ohlc = np.c_[blocks[:,0,0],blocks[:,:,1].max(1),blocks[:,:,2].min(1),blocks[:,-1,3]]
    same = (ohlc==np.rint(five[cols].values*10000)).all(1)
    lots = one.volume.values.reshape(-1,5)
    good = same&np.isclose(lots.sum(1),five.volume.values,atol=1e-6,rtol=0)&(lots.min(1)>0)
    five.loc[~good,'volume'] = 0
    five['t'] += STEP
    b = pd.concat([b.tail(275*D),five],ignore_index=True)
    m = np.vstack([m[-275*D*5:],add])
    valid = np.lib.stride_tricks.sliding_window_view(b.volume.values>0,H+1).all(1)
    return b,m,valid,inputs(b)


def market(k,y):
    return extension(k) if y==TAIL else old.data(k,y)


def flow_data(y,b):
    t,_,_,qty,_ = markets.market('bn',2026) if y in (2026,TAIL) else tape('bn',y)
    if y==TAIL:
        days,bad = checked_flow()
        np.testing.assert_array_equal(b.t.values[-7*D:],days[:,0]+STEP)
        np.testing.assert_array_equal(b.t.values[:-7*D],t.t.values[-275*D:])
        return np.vstack([qty[-275*D:],days[:,1:]])
    np.testing.assert_array_equal(b.t,t.t)
    return qty


def outcomes(q,m,offset):
    start = 5*(q.j.values+1)
    u,line = q.u.values,q.level.values
    ids = start[:,None]+np.arange(60)
    near = np.where(u[:,None]>0,m[ids,1],m[ids,2]).astype('int64')
    contact = u[:,None]*(near-line[:,None])>=0
    price = m[start+offset,0].astype('int64')
    end = m[start+59,3].astype('int64')
    move = u*(end-price)
    over = (u*(m[start+54,3].astype('int64')-line)>0)&(u*(end-line)>0)
    code = np.select([contact[:,:offset].any(1),~contact.any(1),over&(10000*move>=15*price)],[0,1,2],3)
    return code,np.sign(move),((code==1)&(move*10000<=-15*price))


def features(q,b,qty):
    a = q[KEYS+LOCAL].copy()
    j,u = q.j.values,q.u.values
    np.testing.assert_array_equal(a.t,b.t.values[j])
    c = np.rint(b.close.values*1e4)
    high,low = np.rint(b[['high','low']].values.T*1e4)
    g = 10000*abs(q.level.values-c[j])/c[j]
    ix = j[:,None,None]-12*np.arange(24)[None,:,None]-np.arange(12)[None,None,:]
    far = np.where(u[:,None]>0,high[ix].max(2),low[ix].min(2))
    before = c[j[:,None]-12*np.arange(1,25)]
    excursion = np.maximum(0,1e4*u[:,None]*(far-before)/before)
    a['fraction'] = (excursion>=g[:,None]).mean(1)
    a['scaled'] = np.log1p(g/(1+np.median(excursion,axis=1)))
    a['loggap'] = np.log1p(g)
    for lag,prefix in [(1,''),(2,'lag_')]:
        z = qty[j[:,None]-lag-np.arange(12)]
        def pressure(start,stop):
            total,buy = z[:,start:stop].sum(1).T
            return u*(2*buy/total-1)
        a[prefix+'flow'] = pressure(0,3)
        a[prefix+'change'] = pressure(0,3)-pressure(3,12)
    assert np.isfinite(a[SMALL+LOCAL].values).all()
    a['ready'] = np.isfinite(a[FULL+SLOW[-2:]].values).all(1)
    return a


def build(case):
    k,y = case
    b,m,v,x = market(k,y)
    if y==TAIL:
        raw = lp.inputs(lp.grid(k,y,b,x,0),b)
    else:
        raw = read(LEVEL/'locked'/('training.csv.gz' if y<2024 else 'calls.csv.gz'))
        raw = raw[(raw.venue==k)&(raw.year==y)].copy()
    if y==2023:
        raw = raw[(raw.j+12<455*D)|(raw.j>=455*D)].copy()
    a = features(raw,b,flow_data(y,b))
    if y>=2024 or y==TAIL:
        return None,None,a
    a['weight'] = raw.weight
    fit = a if y==2022 else a[a.j<455*D].copy()
    cal = None if y==2022 else a[a.j>=455*D].copy()
    assert v[fit.j.values].all()
    fit['code'],fit['sign'],fit['reversal'] = outcomes(fit,m,2)
    return fit,cal,None


def funding(k,b):
    rates = pd.concat([read(d/'data/funding.csv') for d in EXTRA])
    rates = rates[rates.venue==k].drop_duplicates('stamp').set_index('stamp')
    marks = rates.mark.fillna(b.set_index('t').close.reindex(rates.index))
    assert marks.gt(0).all() and len(rates)==22
    return (marks*rates.rate).to_dict()
