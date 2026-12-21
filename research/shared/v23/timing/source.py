"""Public archive sources. Time range is independent of any issued signals."""
import sys
import json
import gzip
import io
import subprocess
from zipfile import ZipFile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'onset'))
from feed import D,H,STEP,SCALE,MINUTE,cached,hashof,BN,PAIR,pd,np
from settlement import millis,SLOT,parse as parse_funding
from core import COLS

START=millis('2021-12-17')
STOP=millis('2024-09-12')
N=(STOP-START)//MINUTE
assert N==1440000
OK='https://static.okx.com/cdn/okex/traderecords/'


def sources():
    for d in pd.date_range('2021-12-01','2024-09-01',freq='MS'):
        dt=f'{d:%Y-%m}'
        yield 'bar','bn',dt,BN+f'monthly/klines/BTCUSDT/1m/BTCUSDT-1m-{dt}.zip'
        yield 'bar','okx',dt,OK+f'candlesticks/monthly/{d:%Y%m}/{PAIR}-candlesticks-{dt}.zip?v=1001'
        if dt>='2022-09':
            yield 'rate','bn',dt,BN+f'monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{dt}.zip'
            yield 'rate','okx',dt,OK+f'swaprates/monthly/{d:%Y%m}/{PAIR}-fundingrates-{dt}.zip?v=1001'


def verify(*manifests):
    if not __debug__:
        raise RuntimeError('assertions required')
    for name in manifests:
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=HERE,check=True)


def parse(job,cache):
    kind,k,dt,url=job
    if kind=='rate':
        if (k,dt)==('okx','2022-12'):
            # 18 Dec 18:54 UTC is not a scheduled 16:00 print. Keep both times.
            raw=cached(cache,url)
            with ZipFile(io.BytesIO(raw)) as z:
                f=pd.read_csv(z.open(PAIR+'-fundingrates-2022-12.csv'),float_precision='round_trip')
            assert f.instrument_name.eq(PAIR).all() and np.isfinite(f.funding_rate).all()
            offset=f.funding_time%SLOT
            assert f.loc[offset>1000,'funding_time'].tolist()==[1671389640000]
            rows=[dict(venue=k,month=dt,stamp=t//SLOT*SLOT,time_ms=t,rate=r)
                  for t,r in zip(f.funding_time,f.funding_rate)]
            note=dict(response_sha256=hashof(raw),official_sha256='')
        else:
            note,rows=parse_funding(cache,(k,dt,url))
        return dict(kind=kind,venue=k,month=dt,url=url,sha256=note['response_sha256'],
                    official=note['official_sha256'],rows=len(rows),duplicates=0),rows
    raw=cached(cache,url)
    digest=hashof(raw)
    name=url.split('?')[0].split('/')[-1]
    with ZipFile(io.BytesIO(raw)) as z:
        data=z.read(name[:-4]+'.csv')
    hdr=None if data[:1].isdigit() else 0
    frame=pd.read_csv(io.BytesIO(data),header=hdr)
    f=frame.drop_duplicates()
    if k=='bn':
        assert cached(cache,url+'.CHECKSUM').decode().split()==[digest,name]
        t=f.iloc[:,0].to_numpy(dtype='int64')
        assert (f.iloc[:,6].to_numpy()==t+MINUTE-1).all(),dt
        v=f.iloc[:,5].values
    else:
        assert f.instrument_name.eq(PAIR).all() and f.confirm.eq(1).all(),dt
        t=f.open_time.to_numpy(dtype='int64')
        v=f.vol.values*.01
        if f.vol_ccy.notna().any():
            ok=f.vol_ccy.notna().values
            np.testing.assert_allclose(v[ok],f.vol_ccy.values[ok],rtol=0,atol=1e-7)
    x=f.iloc[:,1:5].to_numpy(dtype=float)
    assert np.isfinite(x).all() and (x>0).all() and np.isfinite(v).all() and (v>=0).all()
    assert (x[:,1]==x.max(axis=1)).all() and (x[:,2]==x.min(axis=1)).all()
    assert not (t%MINUTE).any() and len(np.unique(t))==len(t)
    np.testing.assert_allclose(x*SCALE,np.rint(x*SCALE),rtol=0,atol=1e-5)
    np.testing.assert_allclose(v*1000,np.rint(v*1000),rtol=0,atol=1e-5)
    assert x.max()*SCALE<2**31 and v.max()*1000<2**31
    mask=(t>=START)&(t<STOP)
    data=np.column_stack((x*SCALE,v*1000))
    note=dict(kind=kind,venue=k,month=dt,url=url,sha256=digest,official=digest if k=='bn' else '',
              rows=len(f),duplicates=len(frame)-len(f))
    return note,((t[mask]-START)//MINUTE,np.rint(data[mask]).astype('<i4'))


def recover_okx(m,cache,log):
    assert np.flatnonzero(m[:,0]==0).tolist()==[450901,796217,796218]
    for t in (1666753260000,1687472220000):
        url=f'https://www.okx.com/api/v5/market/history-candles?instId={PAIR}&bar=1m&after={t+5*MINUTE}&limit=10'
        raw=cached(cache,url)
        reply=json.loads(raw)
        assert reply['code']=='0'
        q=np.array(reply['data'][::-1],float)
        assert q.shape==(10,9) and (q[:,8]==1).all()
        np.testing.assert_array_equal(q[:,0],t+np.arange(-5,5)*MINUTE)
        np.testing.assert_allclose(q[:,5]*.01,q[:,6],atol=1e-8,rtol=0)
        assert (q[:,1:7]>0).all() and (q[:,2]==q[:,1:5].max(1)).all() and (q[:,3]==q[:,1:5].min(1)).all()
        x=np.column_stack((q[:,1:5]*SCALE,q[:,6]*1000))
        np.testing.assert_allclose(x,np.rint(x),rtol=0,atol=1e-5)
        i=(q[:,0].astype('int64')-START)//MINUTE
        seen=m[i,0]!=0
        np.testing.assert_array_equal(m[i[seen]],np.rint(x[seen]))
        m[i[~seen]]=np.rint(x[~seen]).astype('int32')
        log.append(dict(kind='recovered',venue='okx',month=str(t),url=url,sha256=hashof(raw),
                        official='',rows=10,duplicates=int(seen.sum())))


def acquire(out,cache):
    cache.mkdir(exist_ok=True,parents=True)
    data={k:np.zeros((N,5),dtype='<i4') for k in ['bn','okx']}
    log,rates=[],[]
    with ThreadPoolExecutor(4) as pool:
        for meta,rows in pool.map(lambda j:parse(j,cache),sources()):
            log.append(meta)
            if meta['kind']=='rate':
                rates.extend(rows)
            else:
                i,x=rows
                ar=data[meta['venue']]
                assert not ar[i].any()
                ar[i]=x
    recover_okx(data['okx'],cache,log)
    calendar=pd.DataFrame(rates).sort_values(['venue','stamp'])
    calendar=calendar[calendar.stamp.between(START+275*D*STEP,STOP)]
    for k,m in data.items():
        gap=np.flatnonzero(m[:,0]==0)
        print(k,'missing',len(gap),'zero',sum(m[:,4]==0),'first gaps',gap[:10],flush=True)
        assert not len(gap)
        np.testing.assert_array_equal(calendar[calendar.venue==k].stamp,np.arange(START+275*D*STEP,STOP+1,SLOT))
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(log).to_csv(out/'sources.csv',index=False)
    calendar.to_csv(out/'funding.csv',index=False)
    for k,m in data.items():
        # Store the open relative to the previous minute, high/low/close relative to open.
        m[:,1:4]-=m[:,:1]
        m[1:,0]=np.diff(m[:,0])
        (out/(k+'.gz')).write_bytes(gzip.compress(m.tobytes(),compresslevel=6,mtime=0))


def unpack(k):
    m=np.frombuffer(gzip.decompress((HERE/'data'/(k+'.gz')).read_bytes()),dtype='<i4').reshape(N,5).copy()
    m[:,0]=m[:,0].cumsum()
    m[:,1:4]+=m[:,:1]
    assert (m[:,:4]>0).all() and (m[:,4]>=0).all()
    return m


def tape(k,y):
    base=(y-2022)*365*D
    assert y in (2022,2023)
    m=unpack(k)[base*5:(base+635*D)*5]
    z=m.reshape(-1,5,5)
    volume=z[:,:,4].sum(axis=1)/1000
    volume[(z[:,:,4]==0).any(axis=1)]=0
    b=pd.DataFrame(dict(t=START+(base+1+np.arange(len(z)))*STEP,
       open=z[:,0,0]/SCALE,high=z[:,:,1].max(1)/SCALE,low=z[:,:,2].min(1)/SCALE,
       close=z[:,-1,3]/SCALE,volume=volume))
    assert list(b)==COLS
    valid=np.lib.stride_tricks.sliding_window_view(volume>0,H+1).all(1)
    return b,m[:,:4],valid


if __name__=='__main__':
    acquire(Path(sys.argv[1]),Path(sys.argv[2]))
