"""Reconstruct each venue's own public taker buys. Never infer trade side from OHLC."""
import sys
import io
import gzip
import json
from zipfile import ZipFile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import subprocess

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'timing'))
from source import D,H,STEP,SCALE,MINUTE,SLOT,millis,cached,hashof,BN,parse_funding,pd,np
import feed
from model import inputs

FIRST=millis('2020-02-01')
DAY=D*STEP
W05=HERE.parents[1]/'w05-absorption/history'
DATA=HERE/'data'
SETS=[('bn',2020,330),('bn',2021,330),('bn',2024,360),('bn',2025,360),('okx',2026,90)]


def verify(*names):
    if not __debug__:
        raise RuntimeError('Keep assertions enabled')
    for name in names:
        subprocess.run(['sha256sum','-c','--quiet',name+'.sha256'],cwd=HERE,check=True)
    feed.pinned()
    feed.verify('FEED')
    feed.verify('CALLS')


def get(cache,month):
    name=f'BTCUSDT-1m-{month}.zip'
    u=BN+'monthly/klines/BTCUSDT/1m/'+name
    raw=cached(cache,u)
    digest=hashof(raw)
    assert cached(cache,u+'.CHECKSUM').decode().split()==[digest,name]
    with ZipFile(io.BytesIO(raw)) as z:
        data=z.read(name[:-4]+'.csv')
    q=pd.read_csv(io.BytesIO(data),header=None if data[:1].isdigit() else 0)
    t=q.iloc[:,0].values
    d=pd.Timestamp(month+'-01')
    np.testing.assert_array_equal(t,d.value//10**6+np.arange(d.days_in_month*1440)*MINUTE)
    assert (q.iloc[:,6]==t+MINUTE-1).all()
    x=q.iloc[:,[1,2,3,4,5,9]].values
    assert np.isfinite(x).all() and (x[:,:4]>0).all() and (x[:,5]>=0).all() and (x[:,5]<=x[:,4]).all()
    assert (x[:,1]==x[:,:4].max(1)).all() and (x[:,2]==x[:,:4].min(1)).all()
    scaled=x*SCALE
    scaled[:,4:]=x[:,4:]*1000
    np.testing.assert_allclose(scaled,np.rint(scaled),atol=1e-5,rtol=0)
    assert scaled.max()<2**31
    meta=dict(month=month,kind='minutes',url=u,sha256=digest,official=digest,rows=len(t))
    return meta,int(t[0]),np.rint(scaled).astype('<i4')


def binance(cache,log,first,last,start,days):
    dates=pd.date_range(first,last,freq='MS')
    out=np.zeros((days*1440,6),dtype='<i4')
    with ThreadPoolExecutor(4) as pool:
        for record,t,x in pool.map(lambda d:get(cache,f'{d:%Y-%m}'),dates):
            log.append(record)
            i=(t-start)//MINUTE
            a,b=max(i,0),min(i+len(x),len(out))
            assert not out[a:b].any()
            out[a:b]=x[a-i:b-i]
    assert (out[:,0]>0).all()
    return out


def funding(cache,log):
    rows=[]
    for d in pd.date_range('2020-11-01','2022-08-01',freq='MS'):
        month=f'{d:%Y-%m}'
        url=BN+f'monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{month}.zip'
        a,items=parse_funding(cache,('bn',month,url))
        log.append(dict(month=month,kind='rate',url=url,sha256=a['response_sha256'],
                        official=a['official_sha256'],rows=len(items)))
        rows.extend(items)
    f=pd.DataFrame(rows).sort_values('stamp')
    f=f[f.stamp.between(FIRST+275*DAY,FIRST+935*DAY)]
    np.testing.assert_array_equal(f.stamp,np.arange(FIRST+275*DAY,FIRST+935*DAY+1,SLOT))
    return f


def okx_values():
    # The checked archive streams are contiguous at the join, with ID breaks flagged.
    x=pd.read_csv(W05/'minutes.csv.gz',float_precision='round_trip')
    start=millis('2025-12-16')
    assert x.t.is_unique
    x=x.set_index('t').reindex(start+np.arange(184*1440)*MINUTE)
    p=x[['trades','first','last','o','h','l','c','sats','buy_sats']].to_numpy(float)
    p[:,7:]/=1e8
    tail=np.load(HERE.parents[2]/'okx-minute.npz')['a'][:,:,:9].reshape(-1,9)
    assert tail[0,1]==p[-1,2]+1
    a=np.concatenate((p,tail))
    n,first,last,o,h,l,c,v,buy=a.T
    assert len(n)==365*1440
    ok=(n>0)&(n==last-first+1)&np.r_[True,first[1:]==last[:-1]+1]
    ok[:len(x)] &= x.consecutive.eq(1).values
    ok &= np.isfinite(a).all(1)&(v>0)&(buy>=0)&(buy<=v)
    return a[:,3:7],v,buy,ok


def align(k):
    bars=feed.bars(k)
    m=feed.minute(k,bars)
    ok=feed.usable(k,bars)
    start,days=(0,1000) if k=='bn' else (730,365)
    z=slice(start*D,(start+days)*D)
    b=bars.iloc[z].reset_index(drop=True)
    assert b.t.iloc[0]==feed.START+start*DAY+STEP
    return b,m[z.start*5:z.stop*5],ok[z.start:z.stop-H]


def check_flow(k,prices,v,buy,ok):
    b,m,_=align(k)
    assert len(v)==len(b)*5
    match=(np.abs(prices*SCALE-m)<1e-5).all(1)
    volume=v.reshape(-1,5).sum(1)
    quantity=np.isclose(volume,b.volume.values,atol=1e-6,rtol=1e-7)
    good=(ok&match).reshape(-1,5).all(1)&quantity
    flow=np.column_stack([volume,buy.reshape(-1,5).sum(1)])
    flow[~good]=np.nan
    print(k,'rows',len(good),'unusable',sum(~good),'minute mismatch',sum(~match),flush=True)
    i=np.flatnonzero(~good)
    failures=pd.DataFrame(dict(venue=k,j=i,t=b.t.values[i],minute_ok=ok.reshape(-1,5).all(1)[i],
                               price_ok=match.reshape(-1,5).all(1)[i],volume_ok=quantity[i]))
    return flow,failures


def run(out,cache):
    verify('INPUTS')
    cache.mkdir(exist_ok=True,parents=True)
    log=[]
    early=binance(cache,log,'2020-02-01','2022-08-01',FIRST,935)
    rates=funding(cache,log)
    late=binance(cache,log,'2023-12-01','2026-09-01',feed.START,1000)
    trace=pd.read_csv(feed.HERE/'prices/sources.csv')
    prior=dict(zip(trace.url,trace.sha256))
    assert all(prior[row['url']]==row['sha256'] for row in log[-34:])
    bflow,bad1=check_flow('bn',late[:,:4]/SCALE,late[:,4]/1000,late[:,5]/1000,late[:,4]>0)
    oflow,bad2=check_flow('okx',*okx_values())
    print('early minutes',len(early),'zero volume',sum(early[:,4]==0))
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(log).to_csv(out/'sources.csv',index=False)
    rates.to_csv(out/'funding.csv',index=False)
    pd.concat([bad1,bad2]).to_csv(out/'skipped.csv',index=False)
    early[:,1:4]-=early[:,:1]
    early[1:,0]=np.diff(early[:,0])
    for name,arr in [('early',early),('bn',bflow.astype('<f8')),('okx',oflow.astype('<f8'))]:
        (out/(name+'.gz')).write_bytes(gzip.compress(arr.tobytes(),compresslevel=6,mtime=0))


def unpack():
    a=np.frombuffer(gzip.decompress((DATA/'early.gz').read_bytes()),dtype='<i4').reshape(935*1440,6).copy()
    a[:,0]=a[:,0].cumsum()
    a[:,1:4]+=a[:,:1]
    assert (a[:,:4]>0).all() and (a[:,4]>=a[:,5]).all() and (a[:,5]>=0).all()
    return a


def tape(k,y):
    if y<2024:
        day=(y-2020)*330
        m=unpack()[day*1440:(day+605)*1440]
        z=m.reshape(-1,5,6)
        flow=z[:,:,4:].sum(1)/1000
        gap=(z[:,:,4]==0).any(1)
        b=pd.DataFrame(dict(t=FIRST+day*DAY+(np.arange(len(z))+1)*STEP,
             open=z[:,0,0]/SCALE,high=z[:,:,1].max(1)/SCALE,low=z[:,:,2].min(1)/SCALE,
             close=z[:,-1,3]/SCALE,volume=np.where(gap,0.,flow[:,0])))
        flow[gap]=np.nan
        valid=np.lib.stride_tricks.sliding_window_view(~gap,H+1).all(1)
        return b,m[:,:4],valid,flow,inputs(b)
    b,m,v=align(k)
    flow=np.frombuffer(gzip.decompress((DATA/(k+'.gz')).read_bytes()),dtype='<f8').reshape(len(b),2)
    base=D*365 if y==2025 else 0
    end=base+(365 if k=='okx' else 635)*D
    # As in onset the 17 features may use the day immediately before training.
    x=inputs(feed.bars(k)).iloc[730*D if k=='okx' else 0:].reset_index(drop=True)
    return (b.iloc[base:end].reset_index(drop=True),m[5*base:5*end],
            v[base:end-H],flow[base:end],x.iloc[base:end].reset_index(drop=True))


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
