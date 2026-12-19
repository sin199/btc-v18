"""Historical-neighbor votes, independent of the original sign and all later reviews."""
from pathlib import Path
import sys
import numpy as np
from recovery import (pd,read,tape,save,PREV,D,CUT,N,SOURCES,VENUES,settlements,net)
from scipy.spatial.distance import cdist

H = [30,45,60]
LEFT = CUT-28*D
PICKS = 40


def state(m,q,i):
    end = (i[:,None]+1)*5
    prices = m[end+np.arange(-61,0),3]
    changes = np.diff(np.log(prices),axis=1)
    sigma = np.maximum(np.linalg.norm(changes,axis=1),1e-8)
    x = [changes[:,-j:].sum(1)/sigma for j in (5,30,60)]
    last = prices[:,1:]
    width = np.maximum(np.ptp(last,axis=1),1e-8)
    position = (last[:,-1]-last.min(1))/width
    efficiency = changes.sum(1)/np.maximum(abs(changes).sum(1),1e-8)
    volume = q[end+np.arange(-60,0),0]
    rel = volume[:,-5:].sum(1)*12/volume.sum(1)
    x.extend([position,efficiency,np.log(sigma),rel])
    for minutes in (5,30):
        v,b = q[end+np.arange(-minutes,0)].sum(1).T
        x.append(2*b/v-1)
    return np.column_stack(x)


def pick(x,i,width):
    # x is keyed by absolute original row index. Only labels ending strictly before T.
    j = np.arange(i-28*D,i-12)
    assert 5*(i-j[-1])>61
    current = x[i,:width]
    if not np.isfinite(current).all():
        return [],'missing'
    block = x[j,:width]
    ok = np.isfinite(block).all(1)
    ref = block[ok]
    if len(ref)<PICKS:
        return [],'few'
    indices = j[ok]
    mu = ref.mean(0)
    sd = np.maximum(ref.std(0),1e-10)
    standard = lambda v: np.clip((v-mu)/sd,-5,5)
    distance = cdist(standard(ref),standard(current[None,:]),'sqeuclidean')[:,0]
    order = np.argsort(distance,kind='stable')
    chosen = []
    for k in indices[order]:
        if all(abs(k-prev)>=13 for prev in chosen):
            chosen.append(int(k))
            if len(chosen)==PICKS:
                return chosen,'ok'
    return [],'few'


def votes(m,indices):
    if not indices:
        return np.zeros(3,int)
    start = (np.array(indices)+1)*5+1
    end = start[:,None]+np.array(H)-1
    return np.sign(m[end,3]-m[start,0][:,None]).sum(0).astype(int)


def decisions(venue,m,q,idx):
    # Only historical outcomes of chosen neighbors are accessed when voting.
    x = np.full((N,9),np.nan)
    j = np.arange(LEFT,N-12)
    x[j] = state(m,q,j)
    historical = []
    calls = []
    for i in idx:
        record = dict(i=i)
        for label,width in [('price',7),('flow',9)]:
            chosen,status = pick(x[:i+1],i,width)
            count = votes(m[:5*(i+1)],chosen)
            for h,c in zip(H,count):
                record[f'{label}_vote{h}'] = c
                record[f'{label}{h}'] = np.sign(c)
            record[label+'_status'] = status
            historical.append(dict(venue=venue,i=i,kind=label,
                                **{f'j{r+1}':v for r,v in enumerate(chosen)}))
        calls.append(record)
    return pd.DataFrame(calls),historical


def evaluate(k,track,a,m,cash,summary,tests):
    meta = dict(venue=k,track=track)
    i = a.i.to_numpy()
    original = a.side.to_numpy()
    draw = np.random.default_rng(2206).integers(90,size=(10000,13))
    draw = ((draw[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    days = (i-CUT)//D
    def total(w):
        return np.bincount(days,weights=w,minlength=90)[draw].sum(1)
    groups = [('all',original!=0),('range',(a.regime=='range').to_numpy()),
              *((f'month{j+1}',days//30==j) for j in range(3))]
    for h,wait in [(30,0),(30,1),(30,5),(45,1),(60,1)]:
        start = (i+1)*5+wait
        x = m[start,0] if wait else m[start-1,3]
        y = m[start+h-1,3]
        right = original*(y-x)>0
        if wait==1:
            np.testing.assert_array_equal(a[f'd{h}'],right)
        pay = (start//480+1)*480
        amount = np.where(pay<=start+h,cash[pay//5],0.)
        assert np.isfinite(amount).all()
        price = a[f'price{h}'].to_numpy()
        flow = a[f'flow{h}'].to_numpy()
        for name,s in [('source',original),('price',price),('flow',flow),('agree',original*(flow==original))]:
            sent = s!=0
            good = s*(y-x)>0
            fair = good+.5*(~sent)
            funding = -s*10000*amount/x
            base = net(x,y,s)+funding
            stress = net(x,y,s,10,5)+funding
            if h==30 and wait==1 and name=='flow':
                change = fair-right
                lo,hi = np.quantile(total(change)/total(np.ones(len(a))),[.00625,.99375])
                tests.append(dict(**meta,n=len(a),base=right.mean(),score=fair.mean(),
                                  delta=change.mean(),lo=lo,hi=hi,passed=lo>0))
            for g,mask in [*groups,('long',s==1),('short',s==-1)]:
                keep = sent&mask
                avg = lambda values: values[keep].mean() if keep.any() else np.nan
                summary.append(dict(**meta,h=h,wait=wait,method=name,group=g,n=mask.sum(),
                    sent=keep.sum(),watch=(mask&~sent).sum(),right=good[keep].sum(),accuracy=avg(good),
                    score=fair[mask].mean() if mask.any() else np.nan,original_right=right[mask].sum(),
                    removed_right=(mask&~sent&right).sum(),removed_wrong=(mask&~sent&~right).sum(),
                    fixed=(keep&good&~right).sum(),spoiled=(keep&~good&right).sum(),
                    gross=avg(10000*s*(y/x-1)),funding=avg(funding),net=avg(base),stress=avg(stress)))


def run(src,dest):
    assert __debug__
    dest.mkdir(parents=True)
    base = read(src/'controls.csv.gz')
    allp,choices,summary,tests = [],[],[],[]
    for k in VENUES:
        b,m,q,_,_ = tape(k)
        cash = settlements(k,b)
        rows = base[base.venue==k]
        idx = np.sort(rows.i.unique())
        calls,history = decisions(k,m,q,idx)
        allp.extend(history)
        for track in SOURCES:
            keep = ['venue','track','i','stamp','side','regime','d30','d45','d60']
            a = rows.loc[rows.track==track,keep].merge(calls,on='i',validate='1:1',how='left')
            assert not a.isna().any().any()
            evaluate(k,track,a,m,cash,summary,tests)
            choices.append(a)
        print(k,len(idx),flush=True)
    for file,table in [('indices.csv.gz',pd.DataFrame(allp)),('ledger.csv.gz',pd.concat(choices)),
                       ('summary.csv',pd.DataFrame(summary)),('tests.csv',pd.DataFrame(tests))]:
        save(table,dest/file)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
