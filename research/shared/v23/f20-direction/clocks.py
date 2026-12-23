"""Join fixed clocks and reconstruct only the supplemental ninety days from preceding scores."""
from pathlib import Path
import sys,json,subprocess
ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent/'frequency20'
sys.path.insert(0,str(BASE))
import select20 as base
from select20 import oi,OLD,read,np,pd,MIN,DAY,STEP,GZIP,day0
CUT = day0('2024-06-14')
START = day0('2024-09-17')
NAMES = {2024:'first',2025:'second',2026:'recent',1222:'extra'}
PERIODS = {'main':['first','second'],**{k:[k] for k in ['first','second','recent','extra','early']}}


def verify(*names):
    base.check('LOCK')
    for k in ['INPUTS',*names]:
        subprocess.run(['sha256sum','-c','--quiet',k+'.sha256'],check=True,cwd=ROOT)


def bn(name):
    return read(OLD/'locked'/(name+'.csv.gz')).query("venue=='bn'").copy()


def earlier():
    c = bn('calibration')
    c['day'] = (c.t-STEP)//DAY
    assert c.day.min()==CUT-90 and c.day.max()==CUT+89
    h = json.loads((OLD/'locked/models.json').read_text())['bn']
    for method,tag in [('price20','price'),('f20','full')]:
        c[method] = False
        for side in (1,-1):
            f = c[(c.side==side)&c.ready].copy()
            head = h[str(side)+'_'+tag]
            assert head['mature']<c.t.min()
            f['s'] = oi.predict(f,head)
            mx = f.groupby('day').s.max().reindex(range(CUT-90,CUT+90)).fillna(-np.inf).values
            level = pd.Series(base.rolling(mx,33),index=range(CUT,CUT+90))
            z = f[f.day>=CUT]
            c.loc[z.index,method] = base.crosses(z.day.to_numpy(),z.s.to_numpy(),z.day.map(level).to_numpy())
    a = c[c.price20|c.f20].copy()
    a['period'] = 'early'
    a['block'] = (a.day-CUT)//30+1
    assert (a.t+60*MIN<=(CUT+90)*DAY).all()
    return a


def run(out):
    verify()
    x = read(BASE/'locked/calls.csv.gz').query("venue=='bn' & (f20|price20)")
    f = bn('calls').merge(x[['t','j','side','year','block','day','price20','f20']],
                          on=['t','j','side','year'],validate='one_to_one')
    assert len(x)==len(f)
    f['period'] = f.year.map(NAMES)
    cal = earlier()
    train = bn('training')
    assert train.t.max()+60*MIN<bn('calibration').t.min()
    assert cal.t.max()+60*MIN<f.t.min()
    train = train.assign(price20=False,f20=False,block=0,period='train',day=(train.t-STEP)//DAY)
    cols = ['t','day','j','year','period','block','side','edge','price20','f20']+oi.PRICE
    g = pd.concat([v[cols] for v in [train,cal,f]],ignore_index=True)
    assert g.t.is_monotonic_increasing and g.t.is_unique and g.t.diff().dropna().min()>=30*MIN
    assert not g[g.price20].duplicated(['day','side']).any()
    assert not g[g.f20].duplicated(['day','side']).any()
    counts = g.groupby('period').agg(rows=('t','size'),price20=('price20','sum'),f20=('f20','sum'))
    assert counts.loc[['first','second'],'price20'].sum()==507
    out.mkdir(exist_ok=False)
    g.to_csv(out/'events.csv.gz',index=False,compression=GZIP)
    counts.to_csv(out/'counts.csv')
    print(counts.to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))
