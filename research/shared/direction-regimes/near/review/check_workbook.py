"""Read the saved XLSX back independently. Verify every direction against both public price pairs."""
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from zipfile import ZipFile
import csv
import gzip
import json
import sys
import openpyxl

HERE=Path(__file__).resolve().parents[1]


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def stamps(date):
    return round(date.replace(tzinfo=timezone.utc).timestamp()*1000)


def run(file,out):
    with ZipFile(file) as f:
        check(f.testzip() is None,'corrupt container')
        check(not any('externalLinks' in k or 'vbaProject' in k for k in f.namelist()),'external content')
    book=openpyxl.load_workbook(file,data_only=False)
    check(len(book.sheetnames)==7,'sheet count')
    lead,month,details,switch,waves,depth,notes=book.worksheets
    for page in book:
        for row in page:
            for v in row:
                check(v.data_type not in ('f','e') and v.hyperlink is None,'active content')
    with gzip.open(HERE/'price/market/quotes.csv.gz','rt') as f:
        quotes={(int(a['t']),int(a['lag'])):a for a in csv.DictReader(f)}
    with (HERE/'price/locked/selected.csv').open() as f:
        calls={int(a['t']):a for a in csv.DictReader(f)}
    total=Counter()
    by=Counter()
    changed={}
    seen=set()
    pricechecks=0
    for row in details.iter_rows(min_row=5,values_only=True):
        ms=stamps(row[0])
        check(ms in calls and ms not in seen,'row selection')
        seen.add(ms)
        plan=calls[ms]
        date=row[0].strftime('%Y-%m')
        for d,pos in ((180,9),(360,16)):
            quote=quotes[ms,d]
            start,end=map(lambda x:round(x*100),row[pos:pos+2])
            check(start==int(quote['entry']) and end==int(quote['end']),'quote')
            pricechecks+=2
            if d==180:
                check(stamps(row[23])==int(quote['entry_ms']) and stamps(row[24])==int(quote['end_ms']),'time')
            for j,k in enumerate('PJQ'):
                decision=row[2*j+1]
                val=row[2*j+2] if d==180 else row[13+j]
                avail=plan['Q_act' if k=='Q' else 'P_act']=='1'
                if not avail:
                    check(decision is None and val is None and row[18+j] is None,'absent')
                    continue
                s=1 if int(plan['renew' if k=='J' else 'P'])>0 else -1
                check(decision==('多' if s>0 else '空'),'signal')
                right=int(s*(end-start)>0)
                check(val==('对' if right else '错'),'direction')
                if d==180:
                    net=(s*(10000*(end-start)-float(quote['funding_usdt'])*1.e6)-7*(end+start))/start
                    check(abs(net-row[18+j])<1.e-8,'fee accounting')
                by[date,k,d,'n']+=1
                by[date,k,d,'right']+=right
                total[k,d,'n']+=1
                total[k,d,'right']+=right
        if row[1]!=row[3]:
            changed[ms]=(row[1],row[3],row[7],'改对' if row[14]=='对' else '改错')
    check(seen==set(calls),'unlisted times')
    for row in switch.iter_rows(min_row=5,values_only=True):
        check(changed.pop(stamps(row[0]))==row[1:5],'revisions')
    check(not changed and switch.max_row==18,'revision count')
    for row in month.iter_rows(min_row=5,values_only=True):
        for j,(k,idx) in enumerate([('P',1),('J',1),('Q',6)]):
            got=row[[2,4,7][j]]
            check(row[idx]==by[row[0],k,180,'n'] and got==by[row[0],k,180,'right'],'monthly')
            check(abs(got/row[idx]-row[[3,5,8][j]])<1.e-10,'monthly rate')
    for i,k in enumerate('PJQ',5):
        n=total[k,180,'n']
        check(n==lead.cell(i,2).value and total[k,180,'right']==lead.cell(i,4).value,'headline count')
        for d,c in [(180,5),(360,9)]:
            check(abs(lead.cell(i,c).value-total[k,d,'right']/n)<1.e-12,'headline rate')
    for r in waves.iter_rows(min_row=5,values_only=True):
        check(r[3]==sum(r[4:7]),'wave arithmetic')
    report=dict(sheets=len(book.sheetnames),months=month.max_row-4,unique_clocks=len(seen),revisions=switch.max_row-4,
                price_cells=pricechecks,checks_by_method={k:[total[k,d,'right'] for d in (180,360)] for k in 'PJQ'})
    out.write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
    print(report)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
