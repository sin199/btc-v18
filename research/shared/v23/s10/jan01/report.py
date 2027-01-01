"""Historical replay. Count all clocks, retain abstentions and missing prices."""
from pathlib import Path
from hashlib import sha256
import sys
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from evaluate import net,disjoint,pc,average,MIN
MODELS=['w','C','S','J','d1','d6','l1','g2','follow','fade']


def score(g,meta,k,pair):
    side,w,actual=g[k].to_numpy(),g.w.to_numpy(),g.actual.to_numpy()
    valid=np.isfinite(actual)
    take=(side!=0)&((w!=0) if pair else True)
    use=valid&take
    old=w*actual>0
    hit=side*actual>0
    unique=valid&disjoint(g.t.to_numpy(),take,meta['h'])
    return dict(**meta,sample='same' if pair else 'own',model=k,
        slots=len(take),issued=take.sum(),coverage=pc(take),n=use.sum(),missing=(take&~valid).sum(),
        hits=hit[use].sum(),pct=pc(hit[use]),w_hits=old[use].sum() if pair else None,
        fixed=(use&~old&hit).sum() if pair else None,broken=(use&old&~hit).sum() if pair else None,
        dropped=((w!=0)&(side==0)).sum(),extra=((w==0)&(side!=0)).sum(),
        up_seen=(use&(actual==1)).sum(),up_right=(use&hit&(actual==1)).sum(),
        down_seen=(use&(actual==-1)).sum(),down_right=(use&hit&(actual==-1)).sum(),
        net14=average(net(g,side,14)[use]),net30=average(net(g,side,30)[use]),
        unique_n=unique.sum(),unique_hits=hit[unique].sum(),unique_net14=average(net(g,side,14)[unique]))


def run(out):
    for line in (HERE/'LOCK.sha256').read_text().splitlines():
        digest,rel=line.split()
        assert sha256((HERE/rel).read_bytes()).hexdigest()==digest
    out.mkdir(exist_ok=False)
    src=pd.read_csv(HERE/'locked.csv')
    assert len(src)==306 and not src.duplicated(['venue','h','t']).any()
    rows,ledgers=[],[]
    for (v,h),q in src.groupby(['venue','h']):
        b=pd.read_csv(HERE/'inputs'/f'{v}-1m.csv.gz',index_col='t')
        assert (np.diff(b.index)==MIN).all() and b.close.gt(0).all()
        t=q.t.to_numpy()
        assert len(t)==51 and (np.diff(t)==5*MIN).all()
        for delay in [2,5]:
            start=t+delay*MIN
            stop=start+h*MIN
            assert (start//(480*MIN)==stop//(480*MIN)).all()
            p,r=b.reindex(start),b.reindex(stop)
            good=p.volume.gt(0).to_numpy()&r.volume.gt(0).to_numpy()
            g=q.assign(delay=delay,start=start,stop=stop,entry=p.close.to_numpy(),exit_px=r.close.to_numpy(),
                       reason=np.where(good,'','missing_or_zero_volume'),fund_bp=0.)
            g['actual']=np.sign(g.exit_px-g.entry).where(good)
            for k in MODELS:
                for paired in [False,True]:
                    rows.append(score(g,dict(venue=v,h=h,delay=delay),k,paired))
                if k in ('w','C','J','S'):
                    for bp in (14,30):
                        g[f'{k}_net{bp}']=np.where(g[k].ne(0)&good,net(g,g[k].to_numpy(),bp),np.nan)
            ledgers.append(g)
    pd.DataFrame(rows).to_csv(out/'scores.csv',index=False,float_format='%.8f')
    pd.concat(ledgers).to_csv(out/'ledger.csv',index=False,float_format='%.10f')


if __name__=='__main__':
    run(Path(sys.argv[1]))
