"""Replay the phone and V16 entry variants with unchanged exit and funding conventions."""
import csv,gzip,hashlib,json,sys,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
V21=HERE.parent/'v21-trend'
sys.path.insert(0,str(V21))
from test_trend import tape,rates,value,fill,execute,np,pd,D,H,F,END
Q=3*F
PRE=HERE.parents[1]
REF='reference'


def local(t):
    return pd.to_datetime(t,unit='ms',utc=True).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M')


def write(dest,name,records):
    pd.DataFrame(records).to_csv(dest/(name+'.csv'),index=False,float_format='%.12g')


def phone(dest):
    for r in csv.DictReader((HERE/'inputs/sources.csv').open()):
        blob=gzip.decompress((HERE/'inputs'/(r['name']+'.json.gz')).read_bytes())
        assert hashlib.sha256(blob).hexdigest()==r['sha256']
    obj=json.loads(subprocess.check_output(['node',HERE/'replay.cjs','phone']))
    f=pd.DataFrame(obj['history'])
    assert len(f)==672 and (np.diff(f.t)==Q).all()
    assert not f.live.iloc[-165:].any() and f.live.iloc[-166]==-1
    assert (f.live.iloc[-288:]!=0).sum()==104
    r=obj['now']
    assert r['t']==1797642000000 and r['a']['t']==1797638400000
    (dest/'snapshot.json').write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
    write(dest,'recent',f)
    counts=[]
    for n in [164,288,672]:
        a=f.iloc[-n:]
        for why,rows in a.groupby('reason'):
            counts.append(dict(frames=n,from_time=a.time.iloc[0],reason=why or '趋势跟踪中',n=len(rows)))
    write(dest,'reasons',counts)
    alt=[]
    for mode,row in obj['bundle'].items():
        intervals=row['events']
        for x in intervals:
            alt.append(dict(mode=mode,start=local(x['t']),end=local(x['end']),side=x['s'],status=x['out'],
                        active7d=row['active'],at0900=row['last'],why=row['why']))
        assert all(x['end']<=r['t']-41*H for x in intervals)
    write(dest,'recent_modes',alt)


def replay(anchor):
    origin,start,raw,spot=tape(anchor)
    source=np.r_[raw.ravel(),spot.ravel()].astype('<f8').tobytes()
    out=subprocess.check_output(['node',HERE/'replay.cjs','old',str(origin),str(start),str(len(raw))],input=source)
    return origin,start,raw,json.loads(out)


def shocks(raw,origin,start):
    c=raw[:,3]
    ratio=100*(c[288:]/c[:-288]-1)
    hits=[]
    for j in np.flatnonzero(abs(ratio)>=3):
        i=j+288
        if origin+(i+1)*F<start+D or (hits and i-hits[-1][0]<288):
            continue
        hits.append((i,int(np.sign(ratio[j]))))
    return hits


def captured(raw,origin,trades,hits,detail,key):
    c=raw[:,3]
    active=np.zeros(len(c)+1,int)
    for n,r in enumerate(trades,1):
        left,right=(r['t']-origin)//F,(r['end']-origin)//F
        active[left:right+int(r['out']=='pending')]=n*r['s']
    matched=set()
    total=0
    for i,s in hits:
        j=np.arange(i+1-288,i+1)
        found=j[(s*active[j]>0)&(s*(c[i]/c[j-1]-1)>=.01)]
        if len(found):
            matched.update(abs(active[found]))
            total+=1
        detail.append(dict(**key,event=origin+(i+1)*F,side=s,
                           hit=bool(len(found)),first=origin+F*found[0] if len(found) else None))
    return total,matched


def okx_rates(origin,raw):
    p=PRE/'codex-b'
    a=pd.concat([pd.read_csv(p/'data/okx-funding.csv'),
                 pd.read_csv(p/'versions/last-funding.csv').query("venue=='okx'")])
    idx=(((a.ts_ms+H)//(8*H)*8*H-origin)//F).to_numpy(int)
    assert (np.diff(idx)==96).all() and idx[-1]==len(raw)
    use=idx>0
    amt=np.zeros(len(raw)+1)
    amt[idx[use]]=a.rate.to_numpy()[use]*raw[idx[use]-1,8]
    return amt.cumsum(),idx[0]-96


def horizons(raw,origin,entries):
    rows=[]
    for r in entries:
        a=fill(raw,(r['t']-origin)//F+1)
        row={}
        for h in [30,45,60]:
            b=a+h//5
            if b<=len(raw):
                row[f'right{h}']=int(r['s']*(raw[b-1,3]-raw[a,0])>0)
        rows.append(row)
    return pd.DataFrame(rows)


def main(dest):
    assert __debug__
    dest.mkdir(parents=True)
    phone(dest)
    summaries,book,states,evrows=[],[],[],[]
    ref=pd.read_csv(V21/'results/trades.csv')
    for anchor,label in [(True,REF),(False,'history')]:
        origin,start,raw,panels=replay(anchor)
        fees=rates(anchor,origin,raw)
        hits=shocks(raw,origin,start)
        if anchor:
            assert len(hits)==139
            okx=np.fromfile(PRE/'okx.bin','<f8').reshape(-1,9)
            np.testing.assert_array_equal(okx[:,0],origin+np.arange(len(raw))*F)
            ledger,bound=okx_rates(origin,okx)
        for mode,panel in panels.items():
            entries=panel['events']
            tag=dict(sample=label,mode=mode)
            n=len(entries)
            assert n and sum(panel['at'].values())+panel['active']==panel['total']
            runs=np.array(panel['runs'])/4
            assert runs.sum()*4+panel['active']==panel['total']
            good,matched=captured(raw,origin,entries,hits,evrows,tag)
            nz=sum(r['end']-r['t']+Q*int(r['out']=='pending') for r in entries)//Q
            assert nz==panel['active']
            states.append(dict(**tag,entries=n,active=panel['active'],total=panel['total'],
                    exposure=panel['active']/panel['total'],runs=len(runs),median_wait_hours=np.median(runs),
                    wait_ge_41=int((runs>=41).sum()),max_wait_hours=runs.max(),
                    events=len(hits),hits=good,miss=len(hits)-good,capture=good/len(hits),
                    unmatched=n-len(matched),false_share=1-len(matched)/n))
            if mode=='original' and anchor:
                assert good==24
            bn=execute(entries,'Trend',origin,raw,fees)
            slow=execute(entries,'Delay',origin,raw,fees,2)
            bn['delayed']=slow.funded
            bn['delay_pending']=slow.reason.eq('pending')
            bn['matched']=[j in matched for j in range(1,n+1)]
            bn['close_ms']=[r['end'] for r in entries]
            if mode in ['original','noFlow']:
                method='Trend' if mode=='original' else 'NoFlow'
                old=ref[(ref['sample']==label)&(ref.method==method)]
                for key in ['t','s','entry_ms','exit_ms','funded','stress']:
                    np.testing.assert_allclose(bn[key],old[key],rtol=0,atol=1e-8)
            for venue in (['bn','okx'] if anchor else ['bn']):
                if venue=='bn':
                    frame=bn.copy()
                    price=raw
                else:
                    price=okx[:,1:]
                    frame=execute(entries,'Trend',origin,price,(ledger,np.zeros(len(raw)+1,int)))
                    late=execute(entries,'Delay',origin,price,(ledger,np.zeros(len(raw)+1,int)),2)
                    frame.loc[frame.entry_ms<origin+bound*F,['funding','funded','stress']]=np.nan
                    frame['delayed']=late.funded.where(late.entry_ms>=origin+bound*F)
                    frame['delay_pending']=late.reason.eq('pending')
                    frame['matched']=bn.matched
                    frame['close_ms']=bn.close_ms
                frame=pd.concat([frame,horizons(price,origin,entries)],axis=1)
                frame['time_bj']=frame.t.map(local)
                frame['end_bj']=frame.close_ms.map(local)
                book.append(frame.drop(columns=['method']).assign(venue=venue,**tag))
                for direction in (0,1,-1):
                    x=frame[frame.s==direction] if direction else frame
                    closed=x[x.reason!='pending']
                    net=closed.funded.dropna()
                    summaries.append(dict(venue=venue,**tag,side=direction,n=len(x),pending=len(x)-len(closed),
                        closed=len(closed),gross=closed.gross.mean(),after_fees=closed.net.mean(),
                        funded_n=len(net),positive=(net>0).sum(),mean=net.mean(),total=net.sum(min_count=1),
                        median=net.median(),stress=closed.stress.mean(),
                        delayed=closed.delayed[~closed.delay_pending].mean(),
                        without_top3=net.sort_values().iloc[:-3].mean(),
                        **{f'{var}{h}':int(getattr(x[f'right{h}'],fun)()) for h in [30,45,60]
                          for var,fun in [('n','count'),('right','sum')]}))
            print(label,mode,n,good,flush=True)
    write(dest,'summary',summaries)
    write(dest,'states',states)
    write(dest,'events',evrows)
    write(dest,'calls',pd.concat(book,ignore_index=True))


if __name__=='__main__':
    main(Path(sys.argv[1]))
