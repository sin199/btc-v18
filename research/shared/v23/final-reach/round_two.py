"""Use only the previously pinned strict list. No further search."""
from reach_data import pd,np,sys,Path,check,read,HERE,old,D
from select_reach import ID
from round_one import block,weights,mark,stats,sided,ci,groups


def matched(q,keep):
    # Exact expectation of drawing k out of n without replacement in each stratum.
    block_id = (q.j//D-275)//90
    keys = [q.year,block_id,q.side]
    freq = keep.groupby(keys).transform('mean')
    assert np.isclose(freq.sum(),keep.sum())
    hits = (q.correct*freq).sum()
    return dict(matched_right=hits,matched_accuracy=hits/keep.sum() if keep.any() else np.nan)


def compare(a,q,kept,s,d):
    z = sided(q,s)
    keep = kept.loc[z.index]
    sample = z[keep]
    row = dict(side=s,delay=int(d),n=len(sample),right=sum(sample.correct),
               withheld_wrong=sum(~z.correct&~keep),withheld_right=sum(z.correct&~keep),
               **matched(z,keep))
    for name in ('away','distance'):
        other = mark(a.loc[sample.index],name,d)
        row.update({name+'_right':sum(other.correct),name+'_net':other.net.mean(),
                    name+'_fixed':sum(~other.correct&sample.correct),
                    name+'_spoiled':sum(other.correct&~sample.correct)})
    return row


def paired(q,kept,s,start,draws):
    ref = sided(q,s)
    x = ref[kept.loc[ref.index]]
    a,m,weeks = block(x,start,draws)
    b,_,_ = block(ref,start,draws)
    lo,hi = ci(a)
    l,h = ci(a-b)
    net = x.net.mean()
    n,rate = len(x),x.correct.mean()
    passed = (l>0 if s==0 else
              n>=40 and rate>=.70 and lo>.60 and net>0 and x.joint.any())
    return dict(side=s,n=n,right=sum(x.correct),accuracy=rate,low=lo,high=hi,
                weeks=weeks,draws=sum(np.isfinite(a)),base=len(ref),base_right=sum(ref.correct),
                delta=rate-ref.correct.mean(),delta_low=l,delta_high=h,
                net=net,net_low=ci(m)[0],net_high=ci(m)[1],joint=sum(x.joint),passed=bool(passed))


def run(out):
    check('FORECAST','STRICT','ROUND1')
    ledger = read(HERE/'round1/ledger.csv.gz')
    choices = read(HERE/'strict/decisions.csv.gz')
    f = ledger.merge(choices,on=ID,how='inner',validate='1:1')
    assert len(ledger)==len(choices)==len(f)
    w = pd.concat([read(old.WAVE/'results/members.csv.gz'),read(HERE/'round1/extra_waves.csv.gz')])
    boot = weights()
    tables = dict(summary=[],same_times=[],paired=[])
    for ids,a,ref in groups(f,w):
        keep = a.selected
        for d in ('89','15'):
            q = mark(a,'reach',d)
            for side in (0,1,-1):
                for key,v in [('strict',q[keep]),('withheld',q[~keep]),('full',q)]:
                    tables['summary'].append(dict(**ids,method=key,**stats(ref,v,q,d,side)))
                tables['same_times'].append(dict(**ids,**compare(a,q,keep,side,d)))
                if ids['period']=='main' and d=='89':
                    tables['paired'].append(dict(**ids,**paired(q,keep,side,*boot)))
    out.mkdir(exist_ok=False)
    for tag,rows in tables.items():
        pd.DataFrame(rows).to_csv(out/(tag+'.csv'),index=False)
    p = pd.DataFrame(tables['paired'])
    primary = p[p.clock=='0h']
    assert len(primary)==6
    verdict = 'candidate' if primary.passed.all() else 'retired'
    (out/'decision.txt').write_text(verdict+'\n')
    print(primary.round(5).to_string(index=False))
    print(verdict)


if __name__=='__main__':
    run(Path(sys.argv[1]))
