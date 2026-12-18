"""Post-hoc comparisons only. Never apply these sign flips to a deployed alert."""
from collections import defaultdict
from pathlib import Path
import sys
import gzip, json
from tape import np,pd,START,CUT,END,N,D,F,T,read,tape,HERE
from study import ratio


def uncertainty(i,valid,correct,lo,hi):
    count = (hi-lo)//D
    rng = np.random.default_rng(2202)
    starts = rng.integers(count,size=(10000,(count+6)//7))
    days = ((starts[:,:,None]+np.arange(7))%count).reshape(10000,-1)[:,:count]
    def total(mask):
        return np.bincount((i[mask]-lo)//D,minlength=count)[days].sum(1)
    return np.quantile(total(correct)/total(valid),[.00625,.99375])


def stats(pred,y,domain,side):
    used = domain&(pred==side if side else pred!=0)
    resolved = used&(abs(y)==1)
    hit = resolved&(y==pred)
    row = dict(side=side,sent=int(used.sum()),decided=int(resolved.sum()),correct=int(hit.sum()),
               accuracy=ratio(hit.sum(),resolved.sum()),all_hit=ratio(hit.sum(),used.sum()))
    return row,resolved,hit


def run(src,out):
    assert __debug__
    out.mkdir(parents=True)
    rows = defaultdict(list)
    for k in ('bn','okx'):
        tab = read(src/f'{k}.csv.gz')
        b,m,_,_,_ = tape(k)
        i,y,d,minute,a,r = (tab[c].to_numpy(int) for c in
                            ('i','y','D1','minute','alert','three'))
        np.testing.assert_array_equal(i,np.arange(START,END))
        e = 5*(i+1)
        close15 = np.sign(m[e+15,3]-m[e+1,0])
        # The minute extension covers the 30-minute study. The old 60-minute clock uses its original archive.
        with gzip.open(HERE.parent/f"v19-simple/audit-d1/inputs/{k}-swap.json.gz") as f:
            extra = np.array(json.load(f))
        extra = extra[extra[:,0]>=T+END*F][:12]
        np.testing.assert_array_equal(extra[:,0],T+(END+np.arange(12))*F)
        finish = np.r_[b[:,4],extra[:,4]][i+12]
        np.testing.assert_array_equal(finish[:-4],m[e[:-4]+59,3])
        old = np.sign(finish-m[e+5,0])
        momentum = np.sign(b[i,4]-b[i,1])
        for period,(lo,hi) in dict(year=(START,END),early=(START,CUT),recent=(CUT,END)).items():
            keep = (i>=lo)&(i<hi)
            joint = keep&(abs(y)==1)&(close15!=0)&(old!=0)
            key = dict(venue=k,period=period)
            rows['clocks'].append(dict(**key,n=keep.sum(),first_n=(keep&(abs(y)==1)).sum(),
                first=(d[keep&(abs(y)==1)]==y[keep&(abs(y)==1)]).mean(),
                end15=(close15[keep]==d[keep]).mean(),end55=(old[keep]==d[keep]).mean(),
                joint=joint.sum(),joint_first=(y[joint]==d[joint]).mean(),
                joint_end15=(close15[joint]==d[joint]).mean(),joint_end55=(old[joint]==d[joint]).mean(),
                both_right=(joint&(y==d)&(old==d)).sum(),only_first=(joint&(y==d)&(old!=d)).sum(),
                only_old=(joint&(y!=d)&(old==d)).sum(),both_wrong=(joint&(y!=d)&(old!=d)).sum()))
            if period=='early':
                continue
            # Common eligibility for comparing to the previous 5-minute candle direction.
            for name,pred,domain in [('reverse_D1',-d,keep),('momentum',momentum,keep),
                                    ('reverse_matched',-d,keep&(momentum!=0)),
                                    ('reverse_on_alerts',-d,keep&(a!=0))]:
                for sign in [0,1,-1]:
                    row,valid,hit = stats(pred,y,domain,sign)
                    left,right = uncertainty(i,valid,hit,lo,hi)
                    rows['reverse'].append(dict(**key,method=name,**row,lo=left,hi=right))
            for offset in range(4):
                row,_,_ = stats(-d,y,keep&(i%4==offset),0)
                rows['phase'].append(dict(**key,offset=offset,**row))
            if period=='recent':
                for name,pred,domain in [('three',r,keep),('D1_same',d,keep&(r!=0)),
                                         ('alert',a,keep&(i<N)),('reverse_D1',-d,keep)]:
                    sent = domain&(pred!=0)
                    for minute_limit in [1,3,5,10,15]:
                        done = sent&(minute>=1)&(minute<=minute_limit)
                        mask = done&(abs(y)==1)
                        right = int((mask&(y==pred)).sum())
                        wrong = int(mask.sum()-right)
                        tie = int((done&(y==2)).sum())
                        wait = int(sent.sum()-done.sum())
                        n = int(sent.sum())
                        assert right+wrong+tie+wait==n
                        rows['wait'].append(dict(**key,method=name,minutes=minute_limit,n=n,
                            right=right,wrong=wrong,ambiguous=tie,waiting=wait,
                            right_share=right/n,wrong_share=wrong/n,ambiguous_share=tie/n,waiting_share=wait/n))
        dates = pd.to_datetime(T+i*F,unit='ms',utc=True).strftime('%Y-%m').to_numpy()
        for month in np.unique(dates):
            row,_,_ = stats(-d,y,dates==month,0)
            rows['months'].append(dict(venue=k,month=month,**row))
    for name,table in rows.items():
        pd.DataFrame(table).to_csv(out/f'{name}.csv',index=False,float_format='%.12g')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
