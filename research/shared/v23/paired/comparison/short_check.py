"""Evaluate only the prospective 30m subset declared in SHORT.md, using signed evidence."""
import argparse
import csv
from pathlib import Path

from build import bj, flat, load, require
from direction_check import COMMON, D3, spaced, utc


TAIL = D3[D3.index(utc('2026-12-24T19:30')):]


def summary(rows):
    valid = [r for r in rows if r['state']=='verified']
    def total(fn):
        return sum(fn(r) for r in valid)
    d1,d2,d3 = (total(lambda r:r['actual']==r['sides'][i]) for i in range(3))
    up,down = (total(lambda r:r['actual']==s) for s in (1,-1))
    follow,fade = (total(lambda r:r['actual']*r['trend']==s) for s in (1,-1))
    good_up,good_down = (total(lambda r:r['actual']==r['sides'][2]==s) for s in (1,-1))
    require(good_up+good_down==d3,'side counts')
    best = max(d1,d2,up,down,follow,fade)
    def pct(n,d):
        return round(100*n/d,2) if d else ''
    return {'签发':len(rows),'已核验':len(valid),'到期缺测':len(rows)-len(valid),
            '未提前存证':sum(not r['early'] for r in rows),'D3 对':d3,'D3 准确率 %':pct(d3,len(valid)),
            'D2 对':d2,'D1 对':d1,'固定涨对':up,'固定跌对':down,'平价':len(valid)-up-down,
            '顺势对':follow,'逆势对':fade,'涨判对':good_up,'跌判对':good_down,
            '涨识别率 %':pct(good_up,up),'跌识别率 %':pct(good_down,down),
            '比最强对照多对':d3-best if valid else '',
            '严格领先':('是' if d3>best else '否') if valid else '无结果'}


def assess(study,slots):
    rows = [r for r in flat(study,0) if r['bar'] in slots]
    require([r['bar'] for r in rows]==list(slots) and all(
        r['state'] in ('verified','missing','missed') and r['horizon']==30 for r in rows),
        'incomplete or unsettled 30-minute grid')
    signed = [r for r in rows if 'issued' in r]
    thin = list(spaced(signed))  # New origin for each segment, before looking at outcomes.
    kept = {r['bar'] for r in thin}
    stats = [{'样本':study['label'],'范围':tag,'全段预定':len(slots),'全段漏发':len(slots)-len(signed),
              **summary(members)} for tag,members in [('全段',signed),('非重叠',thin)]]
    audit = [{'样本':study['label'],'收盘时间（北京）':bj(r['bar']),'签发时间（北京）':bj(r.get('issued')),
              '到期时间（北京）':bj(r.get('due')),'非重叠入选':int(r['bar'] in kept),
              '状态':r['state'],'提前存证':int(r['early']) if 'issued' in r else '',
              **dict(zip(('D1','D2','D3'),r.get('sides',('','','')),strict=True)),'实际':r.get('actual',''),
              '原件摘要':r.get('sha','')} for r in rows]
    return stats,audit


def run(later,common,out):
    groups = [(load('later',later),TAIL),(load('common',common),COMMON)]
    totals,detail = [],[]
    for study,slots in groups:
        x,y = assess(study,slots)
        totals.extend(x)
        detail.extend(y)
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in [('summary',totals),('slots',detail)]:
        with (out/(name+'.csv')).open('x',encoding='utf-8-sig',newline='') as f:
            w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
            w.writeheader()
            w.writerows(rows)
    for tag in ('全段','非重叠'):
        results = [r for r in totals if r['范围']==tag]
        print(tag,[(r['D3 对'],r['已核验'],r['比最强对照多对']) for r in results],
              '两段均领先',all(r['严格领先']=='是' for r in results))


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    for name in ('later','common','out'):
        ap.add_argument(name,type=Path)
    args = ap.parse_args()
    run(args.later,args.common,args.out)
