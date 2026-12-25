"""Verify the V23 export from original prices and directions. Python standard library only."""
import csv
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys


STUDIES = [('main','主批',1798078200000,264,2),
           ('later','修正副批',1798093200000,214,3),
           ('common','次日复核',1798161000000,48,3)]
H = (30,45,60)
LABEL = {-1:'跌',0:'平',1:'涨'}
TZ = timezone(timedelta(hours=8))


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_bytes(),parse_float=Decimal)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def stamp(ms):
    sec,rem = divmod(ms,1000)
    return datetime.fromtimestamp(sec,TZ).strftime('%Y-%m-%d %H:%M:%S')+f'.{rem:03}'


def check_study(base,records,key,label,start,count,models):
    directory = base/key
    receipts = read(directory/'receipts.json')
    check(len(receipts)==(count+4)//5,label+' batch count')
    plan = []
    for i,ack in enumerate(receipts,1):
        batch = read(directory/'batches'/f'{i:03}.json')
        check(ack['batch']==batch['batch']==i and (i==1 or batch['previous']==receipts[i-2]),'batch chain')
        calls = batch['forecasts']
        check(len(calls)==min(5,count-len(plan)) and
              sum('issued' in r for r in calls)==ack['count'],'batch coverage')
        plan.extend((row,ack) for row in calls)
    with gzip.open(directory/'crosscheck.jsonl.gz') as f:
        pages = [json.loads(line,parse_float=Decimal) for line in f]
    lookup = {row['key']:row for row in pages}
    check(len(lookup)==len(pages),'duplicate expanded page')

    def check_page(name,path,trade,expiry):
        page = lookup.pop(name)
        ticks = page['page']['ticks']
        check(digest(path)==page['sha256'] and
              [trade['trade_id'],trade['t'],trade['price']] in ticks,name+' trade mismatch')
        if expiry:
            check([trade['previous_trade_id'],trade['previous_t'],trade['previous_price']] in ticks,
                  name+' previous trade mismatch')

    tally = {h:[0]*(models+3) for h in H}
    signed = early = answered = 0
    for slot,(meta,ack) in enumerate(plan,1):
        bar = start+(slot-1)*300000
        name = f'okx-{bar}'
        path = directory/'issues'/(name+'.json')
        lines = [records.pop((label,slot,h)) for h in H]
        check(meta['bar']==bar and all(x['预定收盘']==stamp(bar) for x in lines),name+' grid')
        if meta.get('missing'):
            check(not path.exists() and all(x['状态']=='漏发' and not x['实际签发'] and
                  not any(x[k] for k in ('D1','D2','D3','实际')) for x in lines),name+' filled gap')
            continue
        issue = read(path)
        t = issue['issued']
        q = issue['quote']
        sha = digest(path)
        check(issue['bar']==bar and issue['symbol']=='BTC-USDT-SWAP' and issue['venue']=='okx' and
              bar<=t<bar+90000 and t==meta['issued'] and 0<=t-q['t']<=5000 and
              q['t']<=q['received']<=t and sha==meta['sha256'] and
              issue['price']==meta['price']==q['price']>0,name+' original')
        if key=='later':
            parent = base/'main'/'issues'/path.name
            check(digest(parent)==meta['source_sha256']==issue['source_sha256'],name+' source')
            original = read(parent)
            check(original['issued']==issue['source_issued']<t and
                  all(issue[k]==original[k] for k in ('d1','d2')),name+' parent directions')
        check_page(name+'-0',path,q,False)
        signed += 1
        first = [ack['git_ms']+999,ack['confirmed_ms'],ack.get('http_date_ms',-1000)+999]
        ontime = all(t<=x<t+1800000 for x in first)
        early += ontime
        for j,(h,row) in enumerate(zip(H,lines)):
            due = t+h*60000
            check(row['实际签发']==stamp(t) and row['应到时间']==stamp(due) and
                  row['原件 SHA-256']==sha and row['第一版提交']==ack['commit'] and
                  row['首次到期前存证']==('是' if ontime else '否') and
                  Decimal(row['起点价'])==q['price'] and row['起点成交时间']==stamp(q['t']) and
                  int(row['起点编号'])==q['trade_id'],name+' exported start')
            sides = []
            for m in range(1,models+1):
                k = 'd'+str(m)
                side = issue[k]['directions'][j]
                check(side in (-1,1) and side==meta[k][j] and row[k.upper()]==LABEL[side],
                      name+' signed direction')
                sides.append(side)
            final = directory/'answers'/f'{name}-{h}.json'
            if not final.exists():
                check(row['状态']=='到期未核' and not row['实际'],name+' unverified')
                continue
            proof = read(final)
            end = proof['trade']
            check(proof['sha256']==sha and proof['due']==due and proof['horizon']==h and
                  end['previous_trade_id']+1==end['trade_id'] and
                  end['previous_t']<due<=end['t']<=due+15000,name+' adjacent expiry')
            check_page(name+'-'+str(h),final,end,True)
            for prefix,fields in [('',('首笔编号','到期首笔时间','首笔价格')),
                                  ('previous_',('前一笔编号','前一笔时间','前一笔价格'))]:
                a,b,c = fields
                check(int(row[a])==end[prefix+'trade_id'] and row[b]==stamp(end[prefix+'t']) and
                      Decimal(row[c])==end[prefix+'price'],name+' exported expiry')
            diff = end['price']-q['price']
            y = int(diff>0)-int(diff<0)
            hits = [int(v==y) for v in sides]
            check(row['状态']=='已核验' and row['实际']==LABEL[y] and
                  [int(row[f'D{m+1} 对']) for m in range(models)]==hits,name+' score')
            tally[h] = [x+v for x,v in zip(tally[h],[1,*hits,y==1,y==-1])]
            answered += 1
    check(not lookup and signed==len(list((directory/'issues').glob('*.json'))) and
          answered==len(list((directory/'answers').glob('*.json'))),label+' unmatched evidence')
    print(label,'已签发',signed,'提前存证',early,'漏发',count-signed)
    for h,(n,*hits) in tally.items():
        print(f'  {h} 分钟  已核 {n}  缺测 {signed-n}  '+
              '  '.join(f'D{i+1} 对 {num}' for i,num in enumerate(hits[:-2]))+
              f'  实际涨 {hits[-2]}  跌 {hits[-1]}')


def verify(base):
    files = read(base/'SHA256.json')
    for rel,expected in files.items():
        path = (base/rel).resolve()
        check(base.resolve() in path.parents and digest(path)==expected,'file mismatch '+rel)
    with (base/'V23.csv').open(encoding='utf-8-sig',newline='') as f:
        rows = list(csv.DictReader(f))
    indexed = {(r['样本'],int(r['位置']),int(r['分钟'])):r for r in rows}
    check(len(indexed)==len(rows),'duplicate exported slot')
    for study in STUDIES:
        check_study(base,indexed,*study)
    check(not indexed,'extra rows')
    print('核验完成，共',len(rows),'条预定位置与期限组合。')


if __name__=='__main__':
    verify(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent)
