"""Re-open the saved workbook and compare the cells to the audited exported data."""
import argparse
import csv
import io
import json
import math
from datetime import datetime,timedelta
from pathlib import Path
import zipfile

import openpyxl
from evidence_rows import tables

SHEETS=['核验结论','预设门槛','方向与基准','同批方向','途中与成本','连续方向',
        '行情与偏向','延迟与剩余','逐条签发','逐档核验','取价证据','阅读说明']


def same(a,b,tag):
    if isinstance(b,float):
        equal=isinstance(a,(float,int)) and math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-8)
    else:
        equal=a==b
    if not equal:
        raise ValueError(f'{tag} got {a!r}, expected {b!r}')


def dt(v):
    return datetime(1970,1,1,8)+timedelta(milliseconds=int(v)) if v else None


def read(book,name):
    it=book[name].iter_rows(min_row=5,values_only=True)
    return list(it)


def audit(ledger,primary,output):
    with zipfile.ZipFile(output) as file:
        same(file.testzip(),None,'invalid worksheet ZIP')
        same(any('/externalLinks/' in name for name in file.namelist()),False,'external links')
    report=json.loads((primary/'report.json').read_bytes())
    meta=report['summary']
    idx,state=tables(ledger,meta['asOf'])
    book=openpyxl.load_workbook(output,data_only=False)
    same(book.sheetnames,SHEETS,'sheets')
    for s in book:
        if not s.freeze_panes or (s.title not in (SHEETS[0],SHEETS[-1]) and not s.auto_filter.ref):
            raise ValueError('unusable table '+s.title)
        for row in s:
            for cell in row:
                if cell.data_type in ('e','f') or cell.hyperlink:
                    raise ValueError(f'unexpected formula, error or link in {s.title}/{cell.coordinate}')
    intro=book[SHEETS[0]]
    for begin,terms in [(7,[('30','delay2'),('30','delay5')]),
                        (14,[(str(i),'display') for i in [30,45,60]])]:
        for j,(h,clock) in enumerate(terms):
            for k,model in enumerate(('g2','g3')):
                y=begin+2*j+k
                source=report['comparisons'][h][clock]['all'][model]
                for col,feature in enumerate(('correct','checked','accuracy','pending','missing','watch','calls'),3):
                    same(intro.cell(y,col).value,source[feature],f'overview {h}/{clock}/{model}/{feature}')
    times=read(book,'取价证据')
    n=0
    for n,t in enumerate(csv.DictReader(io.StringIO(idx['trades.csv'].decode())),1):
        x=times[n-1]
        for col,key,cast in [(0,'slot',int),(1,'offset',int),(2,'target',dt),
                             (4,'previous_id',int),(5,'previous_ms',dt),(6,'previous_price',float),
                             (7,'trade_id',int),(8,'trade_ms',dt),(9,'price',float),
                             (10,'lag_ms',int),(11,'checked_ms',dt),(12,'lookup_failures',int),
                             (13,'proof_sha256',str)]:
            same(x[col],cast(t[key]) if t[key] else None,f'proof {n}/{key}')
        same(x[3],dict(pending='待核',missing='缺测',verified='已核')[t['status']],'proof status')
    same(len(times),n,'times')
    same(n,18*meta['issues'],'coverage')
    issues=read(book,'逐条签发')
    same(len(issues),265,'scheduled')
    with (primary/'issues.csv').open(encoding='utf8') as f:
        for item,orig in zip(issues,csv.DictReader(f),strict=True):
            same(item[0],int(orig['slot']),'slot')
            same(item[1],dt(orig['bar']),'bar time')
            same(item[3],dt(orig['issued']),'issue time')
            same(item[-1],orig['sha256'] or None,'issue digest')
            same(item[7],float(orig['price']) if orig['price'] else None,'origin price')
            same(item[8],int(orig['trade_id']) if orig['trade_id'] else None,'origin ID')
            same(item[9],dt(orig['quote_ms']),'trade time')
    actual=read(book,'逐档核验')
    clocks={'签发报价':'display','签发后首笔':'first','晚 2 分钟':'delay2','晚 5 分钟':'delay5'}
    names=['g2','g3','d1','d7']
    direction={'1':'涨','-1':'跌','0':'观望','':'缺输入'}
    with (primary/'observations.csv').open(encoding='utf8') as f:
        data={(int(x['slot']),int(x['horizon']),x['clock']):x for x in csv.DictReader(f)}
    same(len(actual),len(data),'number of predictions')
    for line in actual:
        idx=(line[0],line[1],clocks[line[2]])
        raw=data.pop(idx)
        same(line[3],'是' if raw['separate']=='1' else '否','spacing')
        for j,k in [(4,'issued'),(5,'target_start'),(6,'due')]:
            same(line[j],dt(raw[k]),'target time')
        for j,k in [(8,'entry'),(9,'exit'),(11,'move_bp'),(12,'entry_id'),(13,'exit_id')]:
            same(line[j],float(raw[k]) if raw[k] else None,'value '+k)
        quote=issues[line[0]-1]
        for n,key in enumerate(names):
            vote=raw[key]
            same(line[14+2*n],direction[vote],'direction')
            same(quote[13+3*n+[30,45,60].index(line[1])],direction[vote],'original')
            if vote in ('0',''):
                tag=direction[vote]
            elif raw['status']!='verified':
                tag='待核' if raw['status']=='pending' else '缺测'
            elif raw['actual']=='0':
                tag='持平计错'
            else:
                tag='正确' if raw['actual']==vote else '错误'
            same(line[15+2*n],tag,'outcome')
    same(len(data),0,'omitted prediction')
    for key in ('方向与基准','同批方向'):
        for line in read(book,key):
            item=report['comparisons'][str(line[0])][clocks[line[1]]]['all' if line[2]=='全部' else 'separate'][line[3].lower()]
            if key=='方向与基准':
                for i,field in enumerate(('available','absent','calls','watch','correct','checked','pending',
                                          'missing','accuracy','coverage','verification','low','high'),4):
                    same(line[i],item[field],field)
            else:
                match=item['paired'][line[4].lower()]
                for i,field in enumerate(('n','correct','comparator','corrected','broken','delta','gain','disagree'),5):
                    same(line[i],match[field],'match '+field)
    book.close()
    return {'sheets':len(SHEETS),'signed':meta['issues'],'proof_rows':len(times),
            'clock_rows':len(actual),'pairs':state.get('verified',0)}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('ledger','primary','workbook'):
        p.add_argument(name,type=Path)
    args=p.parse_args()
    print(json.dumps(audit(args.ledger,args.primary,args.workbook)))
