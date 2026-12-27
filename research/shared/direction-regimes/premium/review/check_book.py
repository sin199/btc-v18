"""Open the generated workbook and verify prices, dates, both directions, counts and costs."""
from collections import Counter
import csv
from datetime import timezone
import gzip
import json
import math
from pathlib import Path
import sys
from zipfile import ZipFile
import openpyxl

ROOT=Path(__file__).resolve().parents[1]
MAIN=['P','F','R','H','K_R','K_P']
WIN={'早期':'early','主窗':'primary','最近':'recent'}


def check(ok,why):
    if not ok:
        raise ValueError(why)


def close(x,y):
    return x is None if y is None else x is not None and math.isclose(x,y,rel_tol=1.e-10,abs_tol=1.e-9)


def ms(t):
    return round(t.replace(tzinfo=timezone.utc).timestamp()*1000)


def iterator(name):
    reader=gzip.open if name.endswith('.gz') else open
    with reader(ROOT/name,'rt',encoding='utf-8') as f:
        yield from csv.DictReader(f)


def raw():
    q={}
    # Official H times are disjoint from RG14. Use the historical H quote source directly.
    with gzip.open(ROOT.parent/'spot/prints/results/quote.csv.gz','rt') as f:
        for r in csv.DictReader(f):
            if r['lag'] in ['180','360']:
                q[int(r['t']),int(r['lag'])]=r
    for r in iterator('market/quotes.csv.gz'):
        if r['lag'] in ['180','360']:
            key=(int(r['t']),int(r['lag']))
            check(key not in q,'overlapping reference')
            q[key]=r
    ledger={}
    for name in ['results/ledger.csv.gz','pace/results/ledger.csv.gz']:
        for r in iterator(name):
            if r['model'] in MAIN and r['lag'] in ['180','360']:
                k=r['model'],int(r['t']),int(r['lag'])
                check(k not in ledger,'duplicate')
                ledger[k]=int(r['direction']),r['window']
    return q,ledger


def readback(page):
    prices,votes=raw()
    counts=Counter()
    n=0
    for row in page.iter_rows(min_row=5,values_only=True):
        t=ms(row[0])
        check(ms(row[1])-t==28_800_000,'Beijing date')
        name=row[2]
        side={'多':1,'空':-1}[row[3]]
        window=WIN[row[4]]
        month=row[0].strftime('%Y-%m')
        ok=True
        for lag,i in [(180,6),(360,13)]:
            check(votes.pop((name,t,lag))==(side,window),'roster')
            r=prices[t,lag]
            p,z=int(r['entry']),int(r['end'])
            check(close(row[i],p/100 if p else None) and close(row[i+1],z/100 if z else None),'price')
            right=bool(p and z and (z-p)*side>0)
            ok=ok and right
            status='缺价' if not p*z else '平价' if p==z else '对' if right else '错'
            check(row[i+2]==status,'outcome')
            sec=int(r['hit_sec'])
            first=side*int(r['side'])
            state=('未知' if not p else '未碰线' if sec<0 else
                   '先同向' if first>0 else '先反向' if first<0 else '同秒双碰')
            check(row[i+3]==state and row[i+4]==(sec if sec>=0 else None),'first')
            net=None
            if p*z and r['carry_bp']:
                net=((z-p)*10000*side-7*(p+z))/p-side*float(r['carry_bp'])
            check(close(row[i+5],net),'carry and costs')
            early=right and sec>=300 and int(r['pre_sec'])<0 and first>0
            check(row[i+6]==('是' if early else '否'),'lead')
            counts[name,month,lag,'n']+=1
            counts[name,month,lag,'right']+=right
            counts[name,month,lag,'early']+=early
            counts[name,month,lag,side]+=1
            counts[name,month,lag,side,'hit']+=right
            counts[name,window,lag,'n']+=1
            counts[name,window,lag,'right']+=right
            n+=1
        counts[name,window,'both']+=ok
    check(not votes,'missing detail')
    return counts,n


def run(path,target):
    with ZipFile(path) as file:
        check(file.testzip() is None,'bad spreadsheet')
        check(not any('externalLinks' in k or 'vbaProject' in k for k in file.namelist()),'external data')
    wb=openpyxl.load_workbook(path)
    titles=['读数','方向与成本','逐月','先往哪边','启动漏报','逐条方向','补发与挤出','同刻比较','目标缺口','月包核对','定义']
    check(wb.sheetnames==titles,'worksheet order')
    for sh in wb:
        check(sh.freeze_panes is not None and sh.sheet_state=='visible','visibility')
        for row in sh:
            for c in row:
                check(c.data_type not in ('f','e') and not c.hyperlink,'formula, error or link')
    counts,n=readback(wb['逐条方向'])
    months=set()
    insufficient=Counter()
    for row in wb['逐月'].iter_rows(min_row=5,values_only=True):
        key=(row[2].split()[0],row[0],row[3]*60)
        check(key not in months,'duplicate month')
        months.add(key)
        total=counts[(*key,'n')]
        hit=counts[(*key,'right')]
        if row[1]=='主窗' and row[3]==3 and total<20:
            insufficient[key[0]]+=1
        check(row[4:6]==(total,hit) and close(row[6],hit/total if total else None),'month')
        check(row[13]==counts[(*key,'early')],'early count')
        for k,pos in [(1,7),(-1,10)]:
            a,b=counts[(*key,k)],counts[(*key,k,'hit')]
            check(row[pos:pos+2]==(a,b) and close(row[pos+2],b/a if a else None),'side denominator')
    check(len(months)==2*(3*60+3*36),'complete month roster')
    top=wb['读数']
    for i,method in enumerate(MAIN,5):
        check(top.cell(i,1).value.split()[0]==method,'row label')
        z=counts[method,'primary',180,'n']
        check(z==top.cell(i,2).value and close(top.cell(i,7).value,z/30),'volume')
        check(top.cell(i,8).value==insufficient[method],'thin months')
        check(top.cell(i,9).value==counts[method,'primary','both'],'joint hits')
        for j,d in [(3,180),(5,360)]:
            h=counts[method,'primary',d,'right']
            check(h==top.cell(i,j).value and close(top.cell(i,j+1).value,h/z),'headline')
    sizes={sh.title:sh.max_row for sh in wb}
    wb.close()
    obj=dict(worksheets=len(sizes),price_pairs=n,individual_prices=2*n,month_rows=len(months),
             sheet_heights=sizes,formulas=0,clickable_external_links=0)
    with target.open('x') as f:
        json.dump(obj,f,sort_keys=True,indent=2,ensure_ascii=False)
        f.write('\n')
    print(obj)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
