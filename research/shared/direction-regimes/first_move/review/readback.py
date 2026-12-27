"""Check the exported cells against fixed votes and the earlier independent price grid."""
from datetime import datetime,timedelta,timezone
from math import isclose
from pathlib import Path
from zipfile import ZipFile
import sys
import pandas as pd
import openpyxl
from premium.files import check,dump,require_files
from ..train import ROOT,OLD,verify

LABEL={'主窗':'primary','近期':'recent','早期':'early'}
MODEL={'原判断 O':'O','学终点 E':'E','学首触 J':'J','固定多':'long','固定空':'short',
       '顺 15 分':'move15','逆 15 分':'reverse15','顺首分钟':'move1','逆首分钟':'reverse1'}
METRIC={'终点':'end','首触':'first','严格提前':'early','首触且终点':'joint'}
SIDE={'全部':'all','多':'long','空':'short'}


def compare(a,b):
    check(len(a)==len(b),'columns')
    for i,(x,y) in enumerate(zip(a,b,strict=True)):
        if pd.isna(y):
            ok=x is None
        elif isinstance(y,(str,datetime)):
            ok=x==y
        else:
            ok=x is not None and isclose(x,y,rel_tol=1e-13,abs_tol=1e-10)
        check(ok,f'column {i+1} differs: {x!r} {y!r}')


def table(name,keys):
    data=pd.read_csv(ROOT/name)
    check(not data.duplicated(keys).any(),'unique input '+name)
    return data.set_index(keys).to_dict('index')


def samples():
    votes=table('locked/votes.csv.gz',['t'])
    q=pd.read_csv(OLD/'premium/arrival/grid.csv.gz')
    q=q[q.t.isin(votes)&q.lag.isin([180,360])]
    ticks=q.set_index(['t','lag']).to_dict('index')
    old=pd.read_csv(OLD/'premium/first/results/states.csv.gz').query("model in ['P','H']")
    pre=old.set_index(['t','lag']).pre_sec.to_dict()
    cost=pd.read_csv(ROOT/'results/ledger.csv.gz').query("model=='O'")
    rates=cost.set_index(['t','lag']).funding_bp.to_dict()
    check(len(ticks)==len(votes)*2==len(pre)==len(rates)==4604,'full market')
    tested={180:{},360:{}}
    for (t,lag),r in ticks.items():
        p=votes[t]
        o,j,e=[p[name] for name in 'OJE']
        first=int(r['side'])
        a,b=int(r['entry']),int(r['end'])
        h=int(r['hit_sec'])
        d=(b>a)-(b<a) if a and b else 0
        early=h>=300 and pre[t,lag]==-1 and d==first==j
        def arrow(v):
            check(abs(v)==1,'known sign')
            return '多' if v==1 else '空'
        def endpoint(v):
            if not (a and b):
                return '缺价'
            if not d:
                return '走平'
            return '对' if v==d else '错'
        def crossing(v):
            if not a:
                return '缺价'
            if h<0:
                return '未触'
            if not first:
                return '双触'
            return '先对' if v==first else '先反'
        def difference(signal):
            if j==o:
                return '未改'
            if not signal:
                return '均未中'
            return '改对' if j==signal else '改错'
        def net(v,fee=7):
            if a and b:
                return v*((b-a)*10000/a-rates[t,lag]*o)-(1+b/a)*fee
            return None
        utc=datetime.fromtimestamp(t/1000,timezone.utc).replace(tzinfo=None)
        phase=next(name for name,id_ in LABEL.items() if id_==p['window'])
        tested[lag][utc]=[utc,p['panel'],phase,arrow(o),arrow(j),difference(d),difference(first),
             endpoint(o),endpoint(j),crossing(o),crossing(j),a/100 if a else None,b/100 if b else None,
             h if h>=0 else None,'是' if early else '否',arrow(e),endpoint(e),crossing(e),
             net(o),net(j),net(j,15),utc+timedelta(hours=8)]
    return tested


def audit(file,out):
    verify('RESULTS','LOCK','BOUND_RESULTS','DELAY_RESULTS')
    require_files('FIRST_RESULTS','ARRIVAL_GRID')
    with ZipFile(file) as z:
        check(z.testzip() is None,'zip')
        for key in z.namelist():
            check(not any(s in key for s in ['vbaProject','externalLinks','connections.xml']),'only static data')
            if key.endswith('.rels'):
                check(b'TargetMode="External"' not in z.read(key),'no external links')
            if key.startswith('xl/worksheets/sheet') and key.endswith('.xml'):
                check(b'<f>' not in z.read(key) and b'<f ' not in z.read(key),'no formulas')
    x=openpyxl.load_workbook(file,read_only=True,data_only=False)
    sheets=['读我','主组改错','逐条3分','逐条6分','月度','分组','漏报','两档上限','逐秒']
    check(x.sheetnames==sheets and all(s.sheet_state=='visible' for s in x),'sheet set')
    tests=samples()
    pairs={utc:r for utc,r in tests[180].items() if r[1:3]==['H','主窗'] and r[5]=='改错'}
    check(len(pairs)==207,'adverse flips')
    for sheet,expected in [('主组改错',pairs),('逐条3分',tests[180]),('逐条6分',tests[360])]:
        unseen=set(expected)
        for line in x[sheet].iter_rows(min_row=4,values_only=True):
            unseen.remove(line[0])
            compare(line,expected[line[0]])
        check(not unseen,'complete '+sheet)
    keys=['window','panel','model','lag']
    master=table('results/summary.csv',keys+['side'])
    bymonth={k:v for k,v in table('results/monthly.csv.gz',keys+['month']).items() if k[2] in ('O','E','J')}
    recall=table('results/recall.csv',keys+['edge_s','side'])
    bounds=table('bounds/results/summary.csv',['window','panel','test'])
    delay=table('delay/results/seconds.csv.gz',['window','panel','metric','lag'])
    cover=list(x['读我'].values)
    checked=set()
    for m,minutes,*items in cover[4:10]:
        key=('primary','H',MODEL[m],int(minutes[0])*60,'all')
        r=master[key]
        checked.add(key)
        compare(items,[r[k] for k in ('right','end_rate','same','early','net_bp')])
    check(len(checked)==6 and '207' in cover[12][0],'cover and counts')
    for arr in x['月度'].iter_rows(min_row=4,values_only=True):
        mk,p,w,c,d,*nums=arr
        r=bymonth.pop((LABEL[w],p,MODEL[c],d,mk))
        compare(nums,[r[k] for k in 'n right end_rate same opposite none early long_n long_right short_n short_right net_bp'.split()])
    for arr in x['分组'].iter_rows(min_row=4,values_only=True):
        p,w,c,d,s,*nums=arr
        r=master.pop((LABEL[w],p,MODEL[c],d,SIDE[s]))
        compare(nums,[r[k] for k in ('n right end_rate same opposite none tie no_entry abstain resolved '
                                     'first_if_resolved early both_end gross_bp net_bp stress_bp').split()])
    for arr in x['漏报'].iter_rows(min_row=4,values_only=True):
        p,w,c,d,edge,s,*nums=arr
        r=recall.pop((LABEL[w],p,MODEL[c],d,edge,SIDE[s]))
        compare(nums,[r[k] for k in 'waves same opposite miss recall'.split()])
    for arr in x['两档上限'].iter_rows(min_row=4,values_only=True):
        p,w,tag,*nums=arr
        r=bounds.pop((LABEL[w],p,METRIC[tag]))
        compare(nums,[r[k] for k in ('n both fast_only slow_only conflict neither at_n rate_at_n minimum need70 '
                                     'at_min ideal_new_at_min max_keep70').split()])
    for arr in x['逐秒'].iter_rows(min_row=4,values_only=True):
        p,w,tag,d,*nums=arr
        r=delay.pop((LABEL[w],p,METRIC[tag],d))
        r['delta']=r['J']-r['O']
        compare(nums,[r[k] for k in 'n O E J delta best long short move15 reverse15 move1 reverse1'.split()])
    check(not any([master,recall,bounds,delay,bymonth]),'every table row')
    info=dict(sheets=len(x.sheetnames),receipt_pairs=4604,adverse_examples=207,
              rows_by_sheet=[s.max_row-3 for s in list(x)[1:]],no_formulas_or_external_links=True)
    x.close()
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
