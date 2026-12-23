"""Fixed, training-free direction decision. Prices are integer ten-thousandths of USDT."""
from pathlib import Path
import sys
import subprocess
from concurrent.futures import ProcessPoolExecutor

HERE = Path(__file__).resolve().parent
REV = HERE.parent/'reversal'
sys.path.insert(0,str(REV))
import freeze as old
from freeze import np, pd, read, D, H, STEP, CASES, GZIP

LINES = ('prior','midpoint')


def check(*stages):
    old.check('ACTIONS','RESULTS')
    for name in ('INPUTS',*stages):
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],check=True,cwd=HERE)


def classify(u,level2,bar,ago5,ago60,ago240):
    """Given the first approach bar, return a direction and a reason. No later bars."""
    o,h,l,c = bar
    near = h if u>0 else l
    if u*(level2-2*near)<=0:
        return 0,'touched'
    if h==l or not 10*level2<=10000*u*(level2-2*c)<=40*level2:
        return 0,'range'
    if u*(ago5-ago60)*10000 < 15*ago60:
        return 0,'weak'
    body = u*(c-o)
    edge = u*(near-c)
    if u*(c-ago240)>0 and body>0 and edge*3<=h-l:
        return u,'follow'
    if body<0 and edge*3>=2*(h-l) and u*(near-o)>=-body:
        return -u,'reject'
    return 0,'mixed'


def replay(k,y,b,x,line):
    # Only the first entry from each side can be used. Day-end no-approach
    # rows are for counting opportunities and are never fed into classify().
    assert b.t.iat[0]%86400000==STEP and len(b)%D==0 and (np.diff(b.t.values)==STEP).all()
    valid = (b.volume.to_numpy()>0)&np.isfinite(b[['open','high','low','close','volume']]).all(axis=1).values
    bars = np.rint(b[['open','high','low','close']].fillna(0).values*1e4).astype('int64')
    valid &= (bars>0).all(1)&(bars.max(1)==bars[:,1])&(bars.min(1)==bars[:,2])
    ready = np.isfinite(x.values).all(1)
    t = b.t.values
    last = -D
    result = []
    for d in range(275,len(b)//D):
        start,stop = d*D,min((d+1)*D,len(b)-H)
        prev = bars[start-D:start]
        close = prev[-1,3]
        missing = np.flatnonzero(~valid[start:stop])
        cap = start+int(missing[0]) if len(missing) else stop
        group = []
        for u,col,extreme in [(1,1,prev[:,1].max()),(-1,2,prev[:,2].min())]:
            level2 = 2*extreme if line=='prior' else close+extreme
            row = dict(venue=k,year=y,line=line,day=d,u=u,level2=int(level2),j=-1,t=0,
                       side=0,hour=0,near=False,reason='unreached',state='silent')
            group.append(row)
            if not valid[start-D:start].all():
                row.update(reason='gap')
                continue
            if 10000*u*(level2-2*close)<=25*level2:
                row.update(reason='starts_near')
                continue
            entries = np.flatnonzero(u*(level2-2*bars[start:cap,col])*10000<=25*level2)
            if not len(entries):
                if cap<stop:
                    row.update(reason='gap')
                continue
            j = start+int(entries[0])
            row.update(j=j,t=int(t[j]),hour=int(np.sign(bars[j,3]-bars[j-12,3])),
                       near=bool(u*(level2-2*bars[j,3])*10000<25*level2))
            if not ready[j]:
                row.update(reason='gap')
                continue
            side,why = classify(u,level2,bars[j],*bars[[j-1,j-12,j-48],3])
            row.update(side=side,reason=why)
        if group[0]['j']==group[1]['j']!=-1:
            for row in group:
                row.update(side=0,reason='double')
        for row in sorted(group,key=lambda item:item['j']):
            j = row['j']
            if row['side']==0:
                continue
            if j-last<H:
                row.update(state='cooldown')
            elif last//D==d:
                row.update(state='daily')
            else:
                last = j
                boundary = y in (2024,2025) and any(edge*D-H<=j<edge*D for edge in [365,455])
                row.update(state='boundary' if boundary else 'sent')
        result.extend(group)
    return pd.DataFrame(result)


def generate(case):
    k,y = case
    b,_,_,x = old.data(k,y)
    return pd.concat([replay(k,y,b,x,name) for name in LINES],ignore_index=True)


def run(out):
    check()
    with ProcessPoolExecutor(2) as workers:
        f = pd.concat(list(workers.map(generate,CASES)),ignore_index=True)
    assert not f.duplicated(['venue','year','line','day','u']).any()
    emitted = f[f.state=='sent'].copy()
    assert not emitted.duplicated(['venue','line','t']).any()
    out.mkdir(exist_ok=False)
    f.to_csv(out/'decisions.csv.gz',index=False,compression=GZIP)
    emitted.to_csv(out/'alerts.csv.gz',index=False,compression=GZIP)
    f.groupby(['venue','year','line','u','reason','state']).size().rename('count').reset_index().to_csv(
        out/'counts.csv',index=False)
    print(emitted.groupby(['venue','year','line','side']).size().unstack([2,3],fill_value=0))


if __name__=='__main__':
    run(Path(sys.argv[1]))
