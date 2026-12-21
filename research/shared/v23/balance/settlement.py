"""Download public monthly funding records. Never use funding in the predictors."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

from balance import HERE, check, np, pd
from history import cached,hashof
from engine import read_market, SLOT

OK='https://www.okx.com/api/v5/public/market-data-history?module=3&instType=SWAP&instFamilyList=BTC-USDT&dateAggrType=monthly'
BN='https://data.binance.vision/data/futures/um/monthly/fundingRate/BTCUSDT/'
SYMB='BTC-USDT-SWAP'


def millis(s):
    return int(pd.Timestamp(s,tz='UTC').value//10**6)


def listing(cache):
    dates=pd.date_range('2024-09-01','2026-09-01',freq='MS')
    jobs=[]
    for d in dates:
        if d.year<=2025:
            jobs.append(('bn',str(d.date())[:7],BN+f'BTCUSDT-fundingRate-{d:%Y-%m}.zip'))
    for j in range(0,len(dates),9):
        sub=dates[j:j+9]
        begin=millis(sub[0])+86400000
        end=millis(sub[-1])+172800000
        url=f'{OK}&begin={begin}&end={end}'
        response=json.loads(cached(cache,url))
        assert response['code']=='0'
        items={r['filename']:r['url'] for group in response['data'][0]['details'] for r in group['groupDetails']}
        for d in sub:
            name=f'{SYMB}-fundingrates-{d:%Y-%m}.zip'
            link=items[name]
            assert link.startswith('https://static.okx.com/cdn/okex/traderecords/swaprates/monthly/')
            assert link.split('?')[0].endswith('/'+name)
            jobs.append(('okx',str(d.date())[:7],link))
    return jobs


def parse(cache,job):
    k,month,url=job
    raw=cached(cache,url)
    digest=hashof(raw)
    official=''
    name=url.split('?')[0].split('/')[-1]
    if k=='bn':
        expected=cached(cache,url+'.CHECKSUM').decode().split()
        assert expected==[digest,name]
        official=expected[0]
    with ZipFile(io.BytesIO(raw)) as z:
        records=list(csv.DictReader(io.TextIOWrapper(z.open(name[:-4]+'.csv'),encoding='utf-8-sig')))
    out=[]
    for r in records:
        if k=='bn':
            assert int(r['funding_interval_hours'])==8
            t,rate=int(r['calc_time']),float(r['last_funding_rate'])
        else:
            assert r['instrument_name']==SYMB
            t,rate=int(r['funding_time']),float(r['funding_rate'])
        slot=(t+SLOT//2)//SLOT*SLOT
        assert abs(slot-t)<=1000 and np.isfinite(rate)
        out.append(dict(venue=k,month=month,stamp=slot,time_ms=t,rate=rate))
    assert out
    return dict(venue=k,month=month,url=url,response_sha256=digest,official_sha256=official,rows=len(out)),out


def calendar(k,archive):
    old=read_market(k)[1].sort_index()
    rates=archive[archive.venue==k].set_index('stamp').sort_index().rate
    assert rates.index.is_unique and old.index.is_unique
    common=old.index.intersection(rates.index)
    assert len(common)>10
    diff=(old.loc[common,'rate']-rates.loc[common]).abs().max()
    print(k,len(common),'overlap, largest difference',diff,flush=True)
    assert diff<=1.e-12
    full=old.rate.combine_first(rates).sort_index()
    full=full.loc[millis('2024-09-17'):millis('2026-12-16')]
    np.testing.assert_array_equal(full.index,np.arange(millis('2024-09-17'),millis('2026-12-16')+1,SLOT))
    return full,old


def settlement(k,b):
    check('RATES')
    raw=pd.read_csv(HERE/'funding/archive.csv',float_precision='round_trip')
    rates,old=calendar(k,raw)
    first=int(b.t.iat[0])
    last=int(b.t.iat[-1])
    rates=rates.loc[first:last]
    bars=b.set_index('t')
    mark=old.mark.reindex(rates.index)
    if k=='okx':
        ref=read_market(k)[0].set_index('t').mark
        mark=mark.fillna(ref.reindex(rates.index))
    mark=mark.fillna(bars.close.reindex(rates.index))
    assert mark.gt(0).all()
    return (mark*rates).to_dict()


def run(out,cache):
    cache.mkdir(parents=True,exist_ok=True)
    jobs=listing(cache)
    with ThreadPoolExecutor(3) as pool:
        trace,rows=zip(*pool.map(lambda j:parse(cache,j),jobs))
    df=pd.DataFrame([r for batch in rows for r in batch])
    for k in ['bn','okx']:
        calendar(k,df)
    out.mkdir(parents=True,exist_ok=False)
    df.to_csv(out/'archive.csv',index=False)
    pd.DataFrame(trace).to_csv(out/'sources.csv',index=False)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('cache',type=Path)
    args=p.parse_args()
    run(args.out,args.cache)
