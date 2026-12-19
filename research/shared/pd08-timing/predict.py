"""PD-08: freeze timing and direction before scoring."""
import sys
import subprocess
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd07-touch'))
from first import tapes,matrix,np,pd,labels,D,require
from clock03 import features,LO,N
from numpy.lib.stride_tricks import sliding_window_view as win
POLICIES = ['Week','Pool','NY','Clock1','ClockFull']
HEADS = ['touch','trend','reverse']


def check(*files):
    require('FROZEN','RESULTS','CANDLES','MINUTE')
    for f in ['INPUTS',*files]:
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=H,check=True)


def schedule(b,ready):
    r2 = np.diff(np.log(b[:,4]))**2
    ratio = np.full(N,np.nan)
    j = np.arange(D,N-12)
    num = win(r2,9)[j+3].sum(1)
    denom = win(r2,D)[j-D].sum(1)
    ok = (win(b[:,5],D+13)[j-D].min(1)>0)&(denom>0)
    ratio[j[ok]] = np.sqrt(num[ok]/denom[ok])
    ratio = ratio.reshape(-1,D)[:,:276]
    clock = features(b)
    times = pd.to_datetime(b[:,0]+300000,unit='ms',utc=True).tz_convert('America/New_York')
    ny = np.flatnonzero((times.hour==9)&(times.minute==10))
    full,plans = [],[]
    prior = -100
    for day in range(95,365):
        lo = day*D
        slots = {}
        for name,stride,minimum in [('Week',7,6),('Pool',1,42)]:
            history = ratio[day-56:day:stride]
            val = np.nanmedian(history,axis=0)
            val[np.isfinite(history).sum(0)<minimum] = np.nan
            slots[name] = lo+int(np.nanargmax(val))
        slots['NY'], = ny[(ny>=lo)&(ny<lo+276)]
        cut = np.nanquantile(clock.Clock.to_numpy()[lo-30*D:lo],.98)
        candidates = np.flatnonzero((clock.Clock.to_numpy()[lo:lo+D]>=cut)&
                                    (clock.side.to_numpy()[lo:lo+D]!=0))+lo
        shared = candidates[(candidates<lo+276)&ready[candidates]]
        if len(shared):
            slots['Clock1'] = shared[0]
        used = 0
        for i in candidates:
            if i>=N-12 or i-prior<=6 or used==4:
                continue
            assert ready[i]
            prior = i
            used += 1
            full.append(dict(policy='ClockFull',day=day,i=i))
        for name,i in slots.items():
            if ready[i]:
                plans.append(dict(policy=name,day=day,i=i))
    return pd.DataFrame(plans+full)


def main(out):
    check()
    assert not out.exists()
    def read(path):
        return pd.read_csv(H/('../pd07-touch/frozen/'+path+'.csv'),float_precision='round_trip')
    archive,models = read('calls'),read('models')
    frames = []
    for v,t,b in tapes():
        old = archive[(archive.venue==v)&(archive.start==t)]
        f,ok = matrix(b)
        x = f.drop(columns=['up','down']).to_numpy()
        g = schedule(b,ok)
        a = g.i.to_numpy()
        g['decision_ms'] = b[a+1,0].astype('int64')
        g['trend'] = np.sign(b[a,4]-b[a-12,4]).astype(int)
        g['reverse'] = -g.trend
        for day in range(95,365,30):
            lo,hi = (day-90)*D,day*D
            tr = np.flatnonzero(ok[lo:hi-12])+lo
            tr = tr[(labels(b[:hi],tr).state!='missing').to_numpy()]
            mu,sd = x[tr].mean(0),x[tr].std(0)
            test = g.day.between(day,day+29)
            j = g.loc[test,'i'].to_numpy()
            assert tr.max()+12<hi<=min(j)
            z = np.column_stack([np.ones(len(j)),np.clip((x[j]-mu)/np.where(sd==0,1,sd),-5,5)])
            part = models[(models.venue==v)&(models.start==t)&(models.day==day)]
            for s,key in [(1,'up'),(-1,'down')]:
                row = part[part.side==s].iloc[0]
                assert len(tr)==row.rows and tr[-1]+12==row.train_end
                g.loc[test,key] = z@row.loc['bias':].to_numpy(float)
        g['touch'] = np.where(g.up==g.down,g.trend,np.sign(g.up-g.down)).astype(int)
        compare = g[g.policy=='ClockFull']
        np.testing.assert_array_equal(compare[['i','touch']],old[['i','touch']])
        np.testing.assert_allclose(compare[['up','down']],old[['up','down']],atol=1e-10)
        frames.append(g.assign(venue=v,start=t))
    out.mkdir()
    pd.concat(frames).to_csv(out/'calls.csv',index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
