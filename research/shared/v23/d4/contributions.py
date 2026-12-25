"""Read already signed D4 scores and split their directional sum. No fitting or new forecasts."""
from pathlib import Path
import argparse
from collections import Counter
import csv
import json
from statistics import fmean
import math
import study as s
from study import np,pd,model,require,H
from export_d4 import fmt
import verify_d4

PARTS={'long':'长窗口量价','short':'其他量价','taker':'主动成交','basis':'指数与标记',
       'intercept':'线性常数','trees':'树模型整体'}


def group(key):
    if key.startswith(('flow','weak_response')):
        return 'taker'
    if key.startswith(('index_px','mark_px')):
        return 'basis'
    if key.endswith(('36','72','288')) or key=='day_realized_volatility':
        return 'long'
    return 'short'


def split(r,weights):
    """Express the saved continuation scores with a fixed up-positive sign convention."""
    frame=pd.DataFrame(r['bars'],columns=r['columns'])
    buy=pd.Series(np.nan,index=frame.index)
    buy.iloc[-25:-1]=s.parse_flow(r['taker'],r['bars'],r['bar'])
    features,ref=model.design(frame,buy)
    a=r['d4']
    require(int(ref.iat[-1])==a['reference'] and list(features)==weights['features'],'alignment')
    x=features.iloc[-1]
    require(np.isfinite(x).all(),'missing input')
    for j,h in enumerate(weights['heads']):
        k=a['reference']/2
        raw={n:k*float(x[n])*c for n,c in zip(weights['features'],h['coef'],strict=True)}
        contributions={g:math.fsum(v for n,v in raw.items() if group(n)==g)
                       for g in ('long','short','taker','basis')}
        contributions['intercept']=k*h['offset']
        contributions['trees']=k*a['tree'][j]
        require(abs(math.fsum(raw.values())+contributions['intercept']-k*a['linear'][j])<1e-10,
                'signed linear term')
        total=a['reference']*a['continuation_logits'][j]
        require(abs(math.fsum(contributions.values())-total)<1e-10,'directional sum')
        yield dict(issued=r['issued'],horizon=H[j],side=a['directions'][j],total=total,
                   **contributions,edge72=raw['edge72'])


def rendered(rows,asof):
    n=len(rows)//3
    text=['# 已签发 D4 方向分拆解','',
          f'截至北京时间 {fmt(asof)}，共 {n} 组。下表只使用已签发时保留的输入和分数，包含待到期记录。'
          '此项在观察到连续同向判断后补充，目的在于解释偏向，不用于选择样本、变更方向或验收。','',
          '| 期限 | 判涨 / 已签发 | '+' | '.join(PARTS.values())+' | 方向分均值 |',
          '| --- | '+' | '.join(['---:']*8)+' |']
    for h in H:
        a=[r for r in rows if r['horizon']==h]
        require(len(a)==n and n>0,'horizons')
        values=[f'{h} 分钟',f"{sum(r['side']==1 for r in a)}/{n}"]
        values.extend(f"{fmean(r[t] for r in a):+.5f}" for t in (*PARTS,'total'))
        text.append('| '+' | '.join(values)+' |')
    text.extend(['','正值偏涨，负值偏跌。将原件中的延续分乘以该条的参考方向后，'
                 '所有记录都能按相同方向相加。各列已含组合模型的二分之一权重。'
                 '线性部分直接按导出的原始系数乘以输入值，常数单列。树模型只列实际签发时的整项分数。'
                 '每条分项之和与原分数误差均低于 0.0000000001，表中均值另有显示舍入。','',
                 '长窗口量价包括以 36、72、288 根为窗口的价格、成交量相关线性项及日内波动率。'
                 '主动成交单列净买量、变化与价格响应等 20 项。指数与标记单列 8 项。'
                 '其他量价包括短窗口、趋势持续及衰减等项。一些输入共享归一化尺度。'
                 '主动成交也进入树模型，因此主动成交列只反映线性部分。','',
                 '这些是逻辑分的加法分解，不能解释成概率、收益或各项的独立预测力。'
                 '每个原件的分数见[下载明细](direction-components.csv)，其中 edge72 是最近六小时价格区间位置这一项，已计入长窗口量价。',''])
    return '\n'.join(text)


def export(folder,dest):
    audit=verify_d4.verify(folder)
    weights=model.load()
    require(Counter(map(group,weights['features']))['taker']==20,'expected flow columns')
    rows=[]
    for r in s.originals(folder):
        rows.extend(split(r,weights))
    require(len(rows)==3*audit['issues'],'signed total')
    at=json.loads((folder/'summary.json').read_text())['asof']
    dest.mkdir(parents=True,exist_ok=True)
    with (dest/'direction-components.csv').open('x',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    with (dest/'components.md').open('x',encoding='utf-8') as f:
        f.write(rendered(rows,at))
    print('signed sums checked',len(rows))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('dest',type=Path)
    opt=ap.parse_args()
    export(opt.folder,opt.dest)
