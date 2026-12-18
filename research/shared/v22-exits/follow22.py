"""Post-hoc diagnostics only. The original time limit binds even when the flip is pending."""
from pathlib import Path
import sys
from source22 import np,pd,read,history,net,CUT
from run22 import windows,avg


def follow(src,dest):
    assert __debug__
    dest.mkdir(parents=True)
    rows = []
    for k in ['bn','okx']:
        _,b,_ = history(k)
        for stream in ['D1','alert']:
            saved = read(src/f'{k}-{stream}.csv.gz')
            ix = saved.i.to_numpy(int)
            start = ix+2
            a = b[start,1]
            grid = start[:,None]+np.arange(11)
            s = saved.side.to_numpy(int)
            # First profitable intra-bar print; do not infer the order within one bar.
            first = {}
            for sign in (1,-1):
                d = (sign*s)[:,None]
                best = np.where(d>0,b[grid,2],b[grid,3])
                yes = net(a[:,None],best,d)>0
                first[sign] = np.where(yes.any(1),yes.argmax(1),11)
            for sign in (1,-1):
                d = sign*s
                baseline = net(a,b[start+10,4],d)
                if sign==1:
                    np.testing.assert_allclose(baseline,saved.h55,atol=6e-9,rtol=0)
                profitable = net(a[:,None],b[grid,4],d[:,None])>0
                j = np.where(profitable.any(1),profitable.argmax(1),11)
                # Bar j closes at j+1. Waiting one full bar executes at j+2.
                go = j+2<11
                y = np.where(go,b[start+j+2,1],b[start+10,4])
                pnl = net(a,y,d)
                own,other = first[sign],first[-sign]
                assert (own<=j).all()
                for name,m in windows(ix):
                    loss = m&(baseline<=0)
                    rescued = loss&(pnl>0)
                    hurt = m&(baseline>0)&(pnl<=0)
                    rows.append(dict(venue=k,stream=stream,period=name,orientation=sign,n=int(m.sum()),
                        either=avg((np.minimum(own,other)<11)[m]),both=avg(((own<11)&(other<11))[m]),
                        touched=avg(own[m]<11),first=avg(own[m]<other[m]),
                        tied=avg(((own==other)&(own<11))[m]),closed=avg(j[m]<11),
                        triggered=avg(go[m]),still_winning=avg(pnl[m&go]>0),
                        base_bp=avg(baseline[m]),new_bp=avg(pnl[m]),change=avg(pnl[m]-baseline[m]),
                        base_win=avg(baseline[m]>0),new_win=avg(pnl[m]>0),
                        mean_win=avg(pnl[m&(pnl>0)]),mean_loss=avg(pnl[m&(pnl<0)]),
                        nonwins=int(loss.sum()),touched_loss=int((loss&(own<11)).sum()),
                        closed_loss=int((loss&(j<11)).sum()),actionable_loss=int((loss&go).sum()),
                        rescued=int(rescued.sum()),lost_winner=int(hurt.sum())))
    pd.DataFrame(rows).to_csv(dest/'realization.csv',index=False,float_format='%.10f')


if __name__=='__main__':
    follow(*map(Path,sys.argv[1:]))
