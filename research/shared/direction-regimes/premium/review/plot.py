"""One-page static comparison. All plotted counts come from the two published ledgers."""
from pathlib import Path
import sys
import warnings
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import pandas as pd
import numpy as np
from near.review.chart import face
from ..files import HERE,check,require_files

INK='#122F42'
DARK='#153647'
GREEN='#087968'
AMBER='#A4461C'
SOFT='#4C6270'
LINE='#D7E4E8'
LIGHT='#F1F6F7'


def create(out):
    warnings.filterwarnings('error',message='Glyph .*')
    require_files('RESULTS','PACE_RESULTS','FIRST_RESULTS','FLOOR_RESULTS')
    check(not out.exists(),'existing chart')
    s=pd.concat([pd.read_csv(p/'results/summary.csv') for p in (HERE,HERE/'pace')])
    s=s.query("window=='primary' and side=='all'").set_index(['model','lag'])
    mo=pd.read_csv(HERE/'pace/results/months.csv.gz').query("window=='primary' and lag==180")
    counts=mo.pivot(index='month',columns='model',values='n')
    check(counts.shape==(30,5),'monthly roster')
    for name in ['H','K_R','K_P']:
        check(counts[name].sum()==s.loc[(name,180),'n'],'chart source')
    delta=pd.read_csv(HERE/'pace/results/deltas.csv').query("window=='primary' and lag==180 and rule=='K_R'")
    ins=delta.set_index('action').loc['insert']
    gone=delta.set_index('action').loc['displace']
    bound=pd.read_csv(HERE/'pace/floor/results/minimum.csv').set_index('model').loc['K_R']
    check(ins.n==bound.extras and ins.n<bound.would_need_perfect,'description')
    old,add=s.loc[('H',180),:],s.loc[('K_R',180),:]
    check(old.rate>add.rate and old.rate<.70 and (counts.H<20).sum()>(counts.K_R<20).sum(),'comparison')
    f=plt.figure(figsize=(8.8,12.0),dpi=150,facecolor='white')
    def label(x,y,s,size,c=INK,b=False,ha='left'):
        return f.text(x,y,s,fontsize=size,ha=ha,va='center',color=c,fontproperties=face(b))
    def rule(y,a=.062,b=.94,color=LINE,lw=1):
        f.add_artist(plt.Line2D([a,b],[y,y],transform=f.transFigure,color=color,lw=lw))
    def box(x,y,w,h,c):
        f.add_artist(Rectangle((x,y),w,h,transform=f.transFigure,fc=c,ec='none',zorder=-1))

    label(.06,.96,'BTCUSDT     /     币安永续     ·     历史方向模拟',11,GREEN,True)
    label(.94,.96,'2023.12 — 2026.05    ·    30 个月',10.8,SOFT,True,'right')
    label(.06,.905,'补发减少了信号不足的月份，方向没变准',23,INK,True)
    label(.06,.863,'仅在过去 30 天不足 20 条时尝试用新模型补发。用相同的延迟和 30 分钟观察期核对。',11.2,SOFT)
    for x,title,value,sub,color in [
        (.06,'月均提醒',f'{old.n/30:.1f} → {add.n/30:.1f}','条 / 月',GREEN),
        (.36,'不足 20 条的月份',f'{int((counts.H<20).sum())} → {int((counts.K_R<20).sum())}','个月',GREEN),
        (.66,'第 3 分钟起算的正确率',f'{old.rate:.2%} → {add.rate:.2%}','旧筛选 → 补发后',AMBER)]:
        box(x,.738,.28,.093,LIGHT)
        label(x+.014,.811,title,10.5,SOFT)
        label(x+.014,.782,value,15.8,color,True)
        label(x+.014,.755,sub,9.8,SOFT)
    label(.06,.69,'01    同一批锚点，换个收到时间还能判对吗？',14.3,INK,True)
    label(.94,.691,'目标  ≥ 70%',11.3,AMBER,True,'right')
    # Two numerical columns beside dot positions avoid encoding near-equal rates as bars from zero.
    label(.062,.649,'模拟方法',10.4,SOFT,True)
    label(.363,.649,'提醒',10.2,SOFT,True,'right')
    label(.525,.649,'3 分钟',10.4,GREEN,True,'right')
    label(.669,.649,'6 分钟',10.4,DARK,True,'right')
    label(.83,.649,'45% 至 70%',10.0,SOFT,False,'center')
    rule(.63)
    x0,x1=.708,.93
    def point(rate):
        check(.45<=rate<=.70,'dot range')
        return x0+(rate-.45)/.25*(x1-x0)
    f.add_artist(plt.Line2D([x1,x1],[.406,.627],transform=f.transFigure,ls='--',lw=1.1,color=AMBER))
    for i,(name,title) in enumerate([('P','量价原判'),('F','同刻改方向'),('R','溢价重新选时'),('H','旧筛选'),
                                     ('K_R','旧筛选 + 溢价补发'),('K_P','旧筛选 + 量价补发')]):
        a,b=s.loc[(name,180),:],s.loc[(name,360),:]
        y=.608-i*.036
        if i in (3,4):
            box(.06,y-.017,.88,.034,LIGHT)
        label(.071,y,title,10.7,INK,i in (3,4))
        label(.363,y,str(int(a.n)),10.6,INK,False,'right')
        label(.525,y,f'{a.rate:.2%}',11,GREEN,True,'right')
        label(.669,y,f'{b.rate:.2%}',11,DARK,True,'right')
        rule(y,x0,x1,LINE,.9)
        for yp,rate,color in [(y+.005,a.rate,GREEN),(y-.005,b.rate,DARK)]:
            f.add_artist(plt.Line2D([point(rate)],[yp],color=color,marker='o',markersize=5,transform=f.transFigure))
    rule(.405)
    label(.06,.374,'02    哪些月份少于 20 条？',14.3,INK,True)
    label(.94,.373,'每格为当月条数    /    橙色表示不足',10.1,SOFT,False,'right')
    w=.746/15
    for n in [0,1]:
        y=.335-n*.111
        label(.062,y-.033,'旧筛选',10.1,INK,True)
        label(.062,y-.065,'溢价补发后',10.1,INK,True)
        for j,date in enumerate(counts.index[15*n:15*n+15]):
            x=.192+j*w
            label(x+w/2,y,date[2:].replace('-','/'),8.1,SOFT,False,'center')
            for row,name in enumerate(['H','K_R']):
                v=int(counts.loc[date,name])
                yp=y-.033-row*.032
                box(x+.001,yp-.014,w-.002,.028,'#FCEBDF' if v<20 else '#E6F3EF')
                label(x+w/2,yp,str(v),9.9,AMBER if v<20 else GREEN,True,'center')
    label(.061,.112,f'补发 {int(ins.n)} 条，3 分钟档对 {int(ins.right)} 条。受一小时冷却影响，另有 {int(gone.n)} 条旧提醒被挤出。',11.3,INK,True)
    rule(.089)
    label(.061,.066,'3、6 分钟从锚点 T 起算。首分钟结束后才可判断，实际通知延迟未知。缺价、走平都不计对。',9.5,SOFT)
    label(.061,.042,'来源   Binance Vision 公开逐笔与分钟线    /    RG14 研究复核    /    重用历史，不代表实盘表现',9.3,SOFT)
    f.savefig(out,metadata={'Software':'BTC Research'})
    plt.close(f)


if __name__=='__main__':
    create(Path(sys.argv[1]))
