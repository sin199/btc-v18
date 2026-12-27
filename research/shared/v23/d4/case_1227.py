"""Read-only audit of the fixed 17 calls identified in commit 6a9d102.

Use the standard-library evidence verifier, an independent public trade extract
and the original as-issued files. No training, scoring model, or network calls.
"""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import gzip
from pathlib import Path
import verify_d4 as v
from verify_d4 import STEP, H, check

FIRST, LAST = 514, 530
BARS = v.SLOTS[FIRST-1:LAST]
LO = BARS[0]-25*STEP
HI = BARS[-1]+13*STEP
ZONE = timezone(timedelta(hours=8))


def fmt(t):
    return datetime.fromtimestamp(int(t)/1000,ZONE).isoformat(sep=' ',timespec='milliseconds')[:-6]


def aggregate(path,lo=LO,hi=HI,quotes=None):
    """A consecutive extract from one trade before lo to one at or after hi."""
    check(lo<hi and not lo%STEP and not hi%STEP,'window')
    chunks={}
    wanted=dict(quotes or {})
    last=clock=None
    before=after=0
    with gzip.open(path,'rt',encoding='utf-8',newline='') as f:
        for row in csv.DictReader(f):
            i,t=int(row['tradeId']),int(row['ts'])
            side,size=row['side'],Decimal(row['sz'])
            price=Decimal(row['px'])
            check(i>0 and t>0 and side in ('buy','sell') and size.is_finite() and size>0,'trade field')
            check(price.is_finite() and price>0,'trade price')
            check(row['instId']=='BTC-USDT-SWAP','wrong venue instrument')
            if last is not None:
                check(i==last+1 and t>=clock,'trade gap or time reversal')
            last,clock=i,t
            if t<lo:
                before+=1
                continue
            if t>=hi:
                after+=1
                continue
            start=t-t%STEP
            if i in wanted:
                check(wanted.pop(i)==(t,price),'stored trade mismatch')
            z=chunks.setdefault(start,dict(first=i,buy=Decimal(0),sell=Decimal(0),n=0,
                                           open=price,high=price,low=price))
            z['high']=max(z['high'],price)
            z['low']=min(z['low'],price)
            z['close']=price
            z[side]+=size
            z['last']=i
            z['n']+=1
    check(before==1 and after==1,'boundary trades')
    check(list(chunks)==list(range(lo,hi,STEP)),'missing 5-minute interval')
    check(not wanted,'missing stored trade')
    return chunks


def signed_flows(record,chunks):
    """Compare all 24 lagged source rows, including the previous hour for changes."""
    totals={'sell':Decimal(0),'buy':Decimal(0)}
    t=record['bar']
    expected=range(t-25*STEP,t-STEP,STEP)
    for ts,(observed,sell,buy),bar in zip(expected,record['taker'],record['bars'][-25:-1],strict=True):
        check(int(observed)==ts,'flow offset')
        z=chunks[ts]
        check(ts+STEP==bar[0] and [z[k] for k in ('open','high','low','close')]==bar[1:5],
              'price input mismatch')
        for k,raw in [('sell',sell),('buy',buy)]:
            check(abs(Decimal(raw)-z[k])<Decimal('.000001'),'wrong taker side or size')
            if ts>=t-13*STEP:
                totals[k]+=z[k]
    return totals['buy']/sum(totals.values())


def direction_fields(r,index,actual):
    values={}
    for k in ('d4','d1','d2','d3'):
        side=r[k]['directions'][index]
        values[k.upper()+'方向']={1:'涨',-1:'跌'}[side]
        values[k.upper()+'正确']=int(actual*side>0)
    return values


def case(folder,trades):
    v.verify(folder)
    at=v.read(folder/'summary.json')['asof']
    quotes={}
    def expect(q,prefix=''):
        i=q[prefix+'trade_id']
        pair=q[prefix+'t'],q[prefix+'price']
        check(quotes.setdefault(i,pair)==pair,'inconsistent stored trade')
    for t in BARS:
        expect(v.read(folder/'issues'/f'okx-{t}.json')['quote'])
        for h in H:
            p=folder/'answers'/f'okx-{t}-{h}.json'
            check(p.is_file(),'requires all 51 expiries')
            y=v.read(p)['trade']
            expect(y,'previous_')
            expect(y)
    chunks=aggregate(trades,quotes=quotes)
    with (folder/'comparison.csv').open(encoding='utf-8') as f:
        data={(int(r['bar']),int(r['horizon'])):r for r in csv.DictReader(f)
              if FIRST<=int(r['slot'])<=LAST}
    check(len(data)==17*3,'incomplete case')
    result=[]
    for t in BARS:
        path=folder/'issues'/f'okx-{t}.json'
        r=v.source(path,t,at)
        q,feeds=r['quote'],r['source']['received']
        share=signed_flows(r,chunks)
        last=chunks[t-STEP]
        check([last[k] for k in ('open','high','low','close')]==r['bars'][-1][1:5],
              'latest price input mismatch')
        change=(Decimal(r['bars'][-1][4])/Decimal(r['bars'][-13][4])-1)*100
        for j,h in enumerate(H):
            a=data[t,h]
            check(a['before_30']=='True' and a['state']=='verified','requires all 51 settled, early calls')
            check(r['d4']['directions'][j]==-1,'unexpected case')
            y=v.terminal(folder/'answers'/f'okx-{t}-{h}.json',r,h,v.digest(path),at)
            actual=v.sign(y['price'],q['price'])
            calls=direction_fields(r,j,actual)
            check(all(calls[k.upper()+'正确']==int(a['hit_'+k]) for k in v.MODELS),'hit mismatch')
            rec={'位置':int(a['slot']),'期限（分钟）':h,'研究签发时间':fmt(r['issued']),
                 '收盘时间':fmt(t),'永续收到':fmt(feeds['swap']),'指数收到':fmt(feeds['index']),
                 '标记收到':fmt(feeds['mark']),'主动量收到':fmt(feeds['taker']),'行情到齐':fmt(max(feeds.values())),
                 '价格过去一小时涨跌（%）':f'{change:.5f}','主动量截止':fmt(t-STEP),
                 '近一小时主动买入占比（%）':f'{100*share:.5f}',
                 '起点成交时间':fmt(q['t']),'起点成交编号':q['trade_id'],'起点价':q['price'],
                 '签发时价龄（毫秒）':r['issued']-q['t'],
                 '线性延续分':r['d4']['linear'][j],'树延续分':r['d4']['tree'][j],
                 '合并延续分':r['d4']['continuation_logits'][j],
                 '强信号':'是' if r['d4']['strong'][j] else '否',
                 '非重叠':'是' if a['spaced']=='True' else '否',
                 '到期':fmt(int(a['due'])),'前一笔编号':y['previous_trade_id'],'前一笔时间':fmt(y['previous_t']),
                 '前一笔价格':y['previous_price'],'到期首笔编号':y['trade_id'],'到期首笔时间':fmt(y['t']),
                 '到期首笔价格':y['price'],'实际':{1:'涨',-1:'跌',0:'平'}[actual],
                 **calls,
                 '原件提交':a['commit'],'远端回读':fmt(int(a['confirmed'])),'原件摘要':v.digest(path)}
            result.append(rec)
    for k in ('研究签发时间','起点成交编号','行情到齐','原件摘要'):
        check(len({r[k] for r in result})==len(BARS),'reused '+k)
    return result,chunks


def export(folder,trades,dest):
    results,chunks=case(folder,trades)
    dest.mkdir(parents=True,exist_ok=False)
    with (dest/'records.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(results[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(results)
    with (dest/'flow.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f,lineterminator='\n')
        writer.writerow(['开始（北京）','结束（不含）','首笔编号','末笔编号','笔数','主动卖出（张）','主动买入（张）','开','高','低','收'])
        for t,item in chunks.items():
            writer.writerow([fmt(t),fmt(t+STEP)]+[item[k] for k in ('first','last','n','sell','buy','open','high','low','close')])
    print('ticks',sum(z['n'] for z in chunks.values()),'buckets',len(chunks),'rows',len(results))
    for h in H:
        group=[a for a in results if a['期限（分钟）']==h]
        print(h,'D4',sum(a['D4正确'] for a in group),'D3',sum(a['D3正确'] for a in group),
              'strong',sum(a['强信号']=='是' for a in group),
              'non-overlap',sum(a['非重叠']=='是' for a in group))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    for key in ('snapshot','trades','new_folder'):
        p.add_argument(key,type=Path)
    args=p.parse_args()
    export(args.snapshot,args.trades,args.new_folder)
