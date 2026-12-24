"""Render signed, already-scored observations. No forecasts and no network access."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone, timedelta
from decimal import Decimal
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
HORIZONS = (30,45,60)
BASE = 'https://github.com/sin199/btc-v18/'
TZ = timezone(timedelta(hours=8))
SCHEMA = {
    'main': ('主批',1798078200000,264,'research/v23-d2-ledger-118cb2b','',2,
             'D1 与 D2 同时签发。从一笔成交开始，含三组首次到期后才取得远端回读的记录。'),
    'later': ('修正副批',1798093200000,214,'research/v23-d3-ledger-6be2c33','d3/',3,
              'D3 在看过部分主批结果后登记。沿用同一收盘的 D1 和 D2 方向，三者从 D3 新报价和新签发时刻起算。与主批重叠。'),
    'common': ('次日复核',1798161000000,48,'research/v23-confirm-34740a5','confirmation/',3,
               '前两批全部预定到期后开始。先算完三个版本，再共用一笔最新成交与同一签发毫秒。两段各两小时。'),
}
LABELS = dict(verified='已核验',pending='待核验',missing='到期未核',missed='漏发',upcoming='未到窗口')


def require(ok, why):
    if not ok:
        raise ValueError(why)


def bj(ms):
    if ms is None:
        return ''
    seconds,rem = divmod(ms,1000)
    return datetime.fromtimestamp(seconds,TZ).strftime('%Y-%m-%d %H:%M:%S')+f'.{rem:03}'


def read_csv(path):
    with path.open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def digest(s,length):
    require(re.fullmatch('[0-9a-f]{'+str(length)+'}',s),'invalid hash')
    return s


def prior_sides(previous, current, j):
    """Look only at the immediately preceding scheduled bar, before filtering or settlement."""
    if not previous or 'issued' not in previous:
        return None
    require(current['bar']-previous['bar']==300000, 'missing slot between calls')
    require(all(int(current[k])>int(previous[k]) for k in ('start_id','start_t','issued')),
            'stale start between calls')
    return previous['ends'][j]['sides']


def load(name,root,partial=False):
    label,start,count,branch,sub,model_count,note = SCHEMA[name]
    models = [f'd{i+1}' for i in range(model_count)]
    summary = json.loads((root/'results/summary.json').read_text())
    rows = read_csv(root/'results/paired.csv')
    pins = read_csv(root/'publication.csv')
    lookup = {int(p['bar']):p for p in pins}
    grid = list(range(start,start+count*300000,300000))
    require(len(pins)==len(lookup) and set(lookup)<=set(grid), 'unknown publication')
    require(partial or len(pins)==count,'incomplete publication')
    require(len(rows)==count*3 and [(int(r['bar']),int(r['horizon'])) for r in rows]==
            [(t,h) for t in grid for h in HORIZONS],'incorrect slot grid')
    prefix = 'research/shared/v23/paired/'+sub
    output = dict(key=name,label=label,models=models,start=start,count=count,note=note,
                  repo=BASE,branch=branch,folder=prefix,complete=not partial,rows=[],summary={})
    for i,t in enumerate(grid):
        group = rows[3*i:3*i+3]
        r = group[0]
        pin = lookup.get(t)
        require(all(x['state'] in LABELS for x in group),'unsupported state')
        record = dict(slot=i+1,bar=t)
        output['rows'].append(record)
        if not r.get('issued'):
            require(all(x['state']==r['state'] and not x.get('issued') for x in group)
                    and r['state'] in ('missed','upcoming') and (not pin or pin['status']=='missed'),
                    'inconsistent gap')
            record.update(state=r['state'])
            continue
        fields = ('issued','sha256','start_t','start_id','price','trend')
        require(all(x[k]==r[k] for x in group for k in fields),'different starts per horizon')
        issued = int(r['issued'])
        require(t<=issued<t+90000 and 0<=issued-int(r['start_t'])<=5000,'issue times')
        record.update(issued=issued,sha=digest(r['sha256'],64),start_t=int(r['start_t']),
                      start_id=str(int(r['start_id'])),price=float(r['price']),trend=int(r['trend']),
                      early=False,ends=[])
        if name=='later':
            record.update(parent_issued=int(r['parent_issued']),parent_price=float(r['parent_price']),
                          parent_sha=digest(r['parent_sha256'],64))
        if pin:
            require(pin['status']=='issued' and pin['sha256']==record['sha']
                    and int(pin['issued'])==issued,'changed publication')
            times = [int(pin['committed'])+999,int(pin['confirmed'])]
            if pin['http_date']:
                times.append(int(pin['http_date'])+999)
            early = len(times)==3 and all(issued<=x<issued+1800000 for x in times)
            require(early==all(pin[f]=='1' for f in ('before_git','before_readback','before_http')),
                    'time flag conflict')
            record.update(confirmed=int(pin['confirmed']),commit=digest(pin['commit'],40),early=early)
        for j,(h,raw) in enumerate(zip(HORIZONS,group)):
            target = issued+h*60000
            require(int(raw['due'])==target,'wrong horizon')
            sides = [int(raw[m]) for m in models]
            require(all(x in [-1,1] for x in sides),'unknown side')
            out = dict(due=target,sides=sides,state=raw['state'],spaced=raw['spaced']=='1')
            if i and (prior:=prior_sides(output['rows'][i-1],record,j)):
                out['prior_sides']=prior
            record['ends'].append(out)
            if raw['state']!='verified':
                require(raw['state'] in ('pending','missing') and not raw.get('actual'),'false label')
                continue
            old,new = Decimal(raw['price']),Decimal(raw['end_price'])
            actual = int(new>old)-int(new<old)
            require(actual==int(raw['actual']) and all(int(raw['hit_'+m])==int(actual==s)
                    for m,s in zip(models,sides)),'incorrect outcome')
            require(int(raw['previous_t'])<target<=int(raw['end_t'])<=target+15000 and
                    int(raw['previous_id'])+1==int(raw['end_id']),'not first adjacent trade')
            out.update(actual=actual,previous_id=str(int(raw['previous_id'])),previous_t=int(raw['previous_t']),
                       previous_price=float(raw['previous_price']),end_id=str(int(raw['end_id'])),
                       end_t=int(raw['end_t']),end_price=float(new))
    evidence = root/'sensitivity.csv'
    strict = {int(r['horizon']):r for r in read_csv(evidence if evidence.is_file()
                           else root/'results/sensitivity.csv') if r['rule']=='before_30'}
    for j,h in enumerate(HORIZONS):
        s = summary[str(h)]
        all_rows = flat(output,j)
        for subset,reference in [('all',s),('spaced',s['spaced']),('early',strict[h])]:
            selected = select(all_rows,subset)
            valid = [x for x in selected if x['state']=='verified']
            require(len(valid)==int(reference['verified']), 'denominator')
            for i,m in enumerate(models):
                n = sum(x['actual']==x['sides'][i] for x in valid)
                expect = int(reference[m+'_correct']) if subset=='early' else reference[m]['correct']
                require(n==expect,'incorrect aggregate')
        counts = Counter(x['state'] for x in all_rows)
        require(all(counts[k]==s[k] for k in LABELS),'inconsistent coverage')
        output['summary'][str(h)] = dict(interval=s.get('intervals',{}).get('lift'),
                                         improved=s.get('improvement'))
    return output


def flat(study,j):
    return [dict({k:v for k,v in row.items() if k!='ends'},horizon=HORIZONS[j],
                 **(row['ends'][j] if 'ends' in row else {})) for row in study['rows']]


def select(rows,rule):
    if rule=='all':
        return rows
    return [r for r in rows if r.get(rule)]


def render(data,out):
    raw = json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    html = (HERE/'index.html').read_text()
    code = (HERE/'report.js').read_text()
    style = (HERE/'report.css').read_text()
    require('</script' not in code.lower() and '</style' not in style.lower(),'invalid inline code')
    html = html.replace('<!--STYLE-->','<style>'+style+'</style>').replace(
        '<!--APP-->','<script>\n(()=>{"use strict"; const studies='+raw+';\n'+code+'})();\n</script>')
    with out.open('x') as f:
        f.write(html)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('main',type=Path,help='D1/D2 result folder with publication.csv')
    ap.add_argument('later',type=Path,help='D3 supplementary result folder')
    ap.add_argument('out',type=Path)
    ap.add_argument('--common',type=Path)
    ap.add_argument('--partial',action='store_true')
    a = ap.parse_args()
    require(a.partial or a.common,'complete report needs the confirmation batch')
    data = [load(k,getattr(a,k),a.partial) for k in SCHEMA if getattr(a,k)]
    a.out.mkdir(parents=True,exist_ok=False)
    render(data,a.out/'V23.html')
    from workbook import write
    write(data,a.out)
    print('Checked',len(data),'studies,',sum(d['count'] for d in data)*3,'horizon rows')


if __name__=='__main__':
    main()
