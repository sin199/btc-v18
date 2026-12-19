"""PD-07. Training slices terminate before the first test open. No test labels exported."""
from pathlib import Path
import sys
import subprocess
H = Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd06-forward'))
from train06 import fit, matrix, tapes, np, pd, D, check

KEY = ['venue','start','i']
RULES = ['original','reverse','launch','split','forward','touch','gated']


def require(*files):
    if not __debug__:
        raise RuntimeError('Enable assertions')
    check()
    for f in ('INPUTS',*files):
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=H,check=True)


def labels(b,i,sec=15,closes=False):
    ix = i[:,None]+np.arange(1,13)
    future = b[ix]
    base = b[i,4,None]
    c = future[:,:,4]/base-1
    hi = c if closes else future[:,:,2]/base-1
    lo = c if closes else future[:,:,3]/base-1
    def first(mask):
        return np.where(mask.any(1),mask.argmax(1)+1,13)
    up,down = first(hi>=.0025-1e-12),first(lo<=-.0025+1e-12)
    bar = np.minimum(up,down)
    side = np.sign(down-up)
    end = first(abs(c)>=.005-1e-12)
    move = np.where(end==13,0,np.sign(c[np.arange(len(i)),(end-1)%12])).astype(int)
    latest = bar*300-sec
    earliest = latest if closes else latest-300
    state = np.select([np.full(len(i),sec>=90),(future[:,:,5]<=0).any(1),bar==13,
                       side==0,end==13,move!=side,latest<600,earliest<600],
                      ['expired','missing','quiet','both','small','reversal','fast','uncertain'],'early')
    return pd.DataFrame(dict(i=i,side=side,bar=np.where(bar==13,0,bar),expansion=move,
                    lower_s=np.where(bar<=12,earliest,np.nan),upper_s=np.where(bar<=12,latest,np.nan),
                    state=state,y=side*(state=='early')))


def main(dest):
    require()
    assert not dest.exists()
    frozen = pd.read_csv(H/'../pd06-forward/forecasts/calls.csv')
    models,rows = [],[]
    for v,t,b in tapes():
        f,ready = matrix(b)
        features = f.drop(columns=['up','down'])
        x = features.to_numpy()
        assert x.shape[1]==15
        data = frozen[(frozen.venue==v)&(frozen.start==t)]
        for d in range(95,365,30):
            lo,hi = (d-90)*D,d*D
            tr = np.flatnonzero(ready[lo:hi-12])+lo
            targets = labels(b[:hi],tr)
            valid = targets[targets.state!='missing']
            j = valid.i.to_numpy()
            g = data[data.i.between(hi,hi+30*D-1)][KEY+['decision_ms']+RULES[:5]].copy()
            a = g.i.to_numpy()
            assert j.max()+12<hi<=min(a) and ready[a].all()
            assert np.array_equal(b[a+1,0],g.decision_ms)
            mu,sd = x[j].mean(0),x[j].std(0)
            sd[sd==0]=1
            def z(index):
                return np.column_stack([np.ones(len(index)),np.clip((x[index]-mu)/sd,-5,5)])
            X = z(j)
            for side,name in [(1,'up'),(-1,'down'),(0,'other')]:
                pos = (valid.y==side).to_numpy(float)
                beta = fit(X,pos)
                g[name] = z(a)@beta
                models.append(dict(venue=v,start=t,day=d,side=side,rows=len(j),pos=int(pos.sum()),
                              train_end=j.max()+12,test_start=hi,bias=beta[0],**dict(zip(features,beta[1:]))))
            g['touch'] = np.where(g.up==g.down,g.original,np.sign(g.up-g.down)).astype(int)
            g['gated'] = g.touch*(g[['up','down']].max(axis=1)>g.other)
            rows.append(g)
    book = pd.concat(rows)
    assert len(book)==len(frozen)==1021 and len(models)==108 and not book.duplicated(KEY).any()
    dest.mkdir()
    pd.DataFrame(models).to_csv(dest/'models.csv',index=False)
    book.to_csv(dest/'calls.csv',index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
