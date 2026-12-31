"""Replay two explicitly identified G2 long observations against public OKX trades.
Quotes are public market observations only. No site/browser or account access.
Run online: python3 receipts.py --collect; replay: python3 receipts.py.
"""
from datetime import datetime,timezone,timedelta
from decimal import Decimal
from pathlib import Path
import json, hashlib, subprocess, sys, time, urllib.parse

ROOT=Path(__file__).parent
RAW=ROOT/'raw'
ZONE=timezone(timedelta(hours=8))
MARKET='BTC-USDT-SWAP'
BASE='https://www.okx.com/api/v5/market/'
samples=[("16:35:03.714",3375121705,'51095.9','50989.6'),("16:45:03.637",3375136585,'51050.1','50950.0')]
def ms(label):
    return round(datetime.fromisoformat("2026-12-31T"+label+"+08:00").timestamp()*1000)
def bj(t):
    return datetime.fromtimestamp(t/1000, ZONE).strftime('%H:%M:%S.%f')[:-3]
manifest={}
def get(name,endpoint='history-trades',**opts):
    url=BASE+endpoint+'?'+urllib.parse.urlencode(dict(instId=MARKET,**opts))
    file=RAW/(name+'.json')
    if '--collect' in sys.argv and not file.exists():
        RAW.mkdir(exist_ok=True)
        time.sleep(.18)
        raw=subprocess.check_output(['curl','-sfS','--max-time','15',url])
        data=json.loads(raw)
        assert data['code']=='0' and data['data'],data
        file.write_bytes(raw)
    raw=file.read_bytes()
    data=json.loads(raw)
    manifest[name]=[url,hashlib.sha256(raw).hexdigest()]
    assert data['code']=='0' and data['data']
    return data['data']
def trade(row):
    assert row['instId']==MARKET and Decimal(row['px'])>0
    return int(row['tradeId']),int(row['ts']),Decimal(row['px'])
def ticket(x):
    return {'trade_id':x[0],'t':x[1],'beijing':bj(x[1]),'px':str(x[2])}
def pair(name,due):
    prior=trade(get(name+'-prior',type=2,after=due,limit=1)[0])
    source=get(name+'-both',type=1,after=prior[0]+2,limit=2)
    prev,first=sorted(trade(x) for x in source)
    assert prev==prior and first[0]==prev[0]+1 and prev[1]<due<=first[1]<=due+15000
    return prev,first
def run():
    info=[]
    candles=get('minutes','history-candles',bar='1m',after=ms('17:47:00'),limit=75)
    minutes=sorted([(int(r[0]),Decimal(r[2]),Decimal(r[3]),Decimal(r[4])) for r in candles if r[-1]=='1'])
    assert len(minutes)==75 and all(b[0]-a[0]==60000 for a,b in zip(minutes,minutes[1:]))
    for label,ident,base,stop in samples:
        t=ms(label)
        slot=t//300000*300000
        entry,sl=Decimal(base),Decimal(stop)
        tp1=2*entry-sl
        tp2=3*entry-2*sl
        tag=label[:5].replace(':','')
        q=trade(get(tag+'-origin',type=1,after=ident+1,limit=1)[0])
        assert q[0]==ident and slot<=q[1]<=t and t-q[1]<=5000 and q[2]==entry
        signal=dict(issued=bj(t),origin=ticket(q),sl=str(sl),tp1=str(tp1),tp2=str(tp2),settled=[])
        path=[x for x in minutes if slot<=x[0]<slot+300000]
        assert len(path)==5
        low=min(x[2] for x in path)
        high=max(x[1] for x in path)
        signal.update(candle_low=str(low),candle_high=str(high),possible_touch_minutes=[bj(x[0]) for x in path if x[2]<=sl or x[1]>=tp1])
        print(signal,flush=True)
        for h in [30,45,60]:
            due=t+h*60000
            prev,first=pair(tag+'-'+str(h),due)
            assert first[0]>ident
            settled=dict(minutes=h,due=bj(due),prev=ticket(prev),end=ticket(first),delta=str(first[2]-entry),bp=str(round((first[2]/entry-1)*10000,3)),correct=first[2]>entry)
            signal['settled'].append(settled)
            print(settled,flush=True)
        info.append(signal)
    for path,obj in [('receipts.json',info),('manifest.json',manifest)]:
        file=ROOT/path
        report=json.dumps(obj,ensure_ascii=False,indent=2)+'\n'
        if '--collect' in sys.argv:
            file.write_text(report)
        else:
            assert file.read_text()==report
if __name__=='__main__':run()
