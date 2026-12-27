"""Mobile chart derived solely from the public tables."""
from pathlib import Path
import sys
import warnings
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from near.review.chart import face
from premium.files import check
from ..train import ROOT,verify

INK='#112F41'
TEAL='#006E64'
RUST='#AB411D'
GRAY='#475F70'
LIGHT='#DCE7EB'
PAPER='#F1F6F7'


def create(out):
    verify('RESULTS','DELAY_RESULTS')
    check(not out.exists(),'existing chart')
    warnings.filterwarnings('error',message='Glyph .*')
    s=pd.read_csv(ROOT/'results/summary.csv').query(
        "window=='primary' and panel=='H' and side=='all'").set_index(['model','lag'])
    flip=pd.read_csv(ROOT/'results/changes.csv').query(
        "window=='primary' and panel=='H' and lag==180 and against=='O' and metric=='right'").iloc[0]
    series=pd.read_csv(ROOT/'delay/results/seconds.csv.gz').query(
        "panel=='P' and metric=='first' and window!='early'")
    base=s.loc[('O',180)]
    trial=s.loc[('J',180)]
    check(flip.changed==flip.lost+flip.gained and base.right-trial.right==flip.lost-flip.gained,
          'flip decomposition')
    fig=plt.figure(figsize=(8.2,11.9),dpi=160,facecolor='white')
    def words(x,y,txt,size=11,color=INK,bold=False,ha='left'):
        return fig.text(x,y,txt,fontproperties=face(bold),fontsize=size,ha=ha,va='center',color=color)
    def block(x,y,w,h,c):
        fig.add_artist(Rectangle((x,y),w,h,color=c,lw=0,transform=fig.transFigure,zorder=0))
    def line(y):
        block(.058,y,.884,.0012,LIGHT)
    words(.058,.962,'BTCUSDT   /   币安永续     •     历史模拟',12,TEAL,True)
    words(.942,.962,'RG15   /   开仓方向',11,GRAY,True,'right')
    line(.94)
    words(.056,.899,f'改了 {flip.changed} 次方向，半小时后少对 {base.right-trial.right} 次',22.6,INK,True)
    words(.058,.859,f'主组 H   ·   2023.12 至 2026.05   ·   同一批 {base.n} 条提醒   ·   月均 {base.n/30:.1f} 条',12,GRAY)
    block(.058,.783,.884,.049,PAPER)
    words(.075,.808,f'模拟 3 分钟收到     改对 {flip.gained} 条',12,TEAL,True)
    words(.497,.808,f'改错 {flip.lost} 条',12,RUST,True)
    words(.919,.808,'目标 70%',12,INK,True,'right')
    words(.058,.744,'01   比较收到后 30 分钟的多空方向',14,INK,True)
    headers=['判断方法','3 分钟对 / 总数','准确率','6 分钟对 / 总数','准确率']
    points=[.058,.423,.572,.797,.94]
    for i,(x,k) in enumerate(zip(points,headers,strict=True)):
        words(x,.706,k,10.8,GRAY,False,'right' if i else 'left')
    line(.687)
    for i,(k,name,tone) in enumerate([('O','原判断 O',TEAL),('E','学终点 E',INK),('J','学首触 J',RUST)]):
        y=.666-.037*i
        words(.058,y,name,12,tone,True)
        for lag,j in [(180,1),(360,3)]:
            r=s.loc[(k,lag)]
            words(points[j],y,f'{r.right} / {r.n}',11.5,INK,False,'right')
            words(points[j+1],y,f'{r.end_rate:.2%}',12,tone,True,'right')
    line(.568)
    words(.058,.534,'02   先走出 0.20% 的方向对不对',14,INK,True)
    words(.941,.534,'主组 H   /   3 分钟收到',10.7,GRAY,False,'right')
    for j,(row,name) in enumerate([(base,'原判断 O'),(trial,'学首触 J')]):
        y=.482-j*.049
        words(.058,y,name,11.4,INK,True)
        x=.236
        for k,title,c in [('same','先对',TEAL),('opposite','先反',RUST),('none','未触及',LIGHT)]:
            n=row[k]
            w=.705*n/row.n
            block(x,y-.0185,w-.0015,.037,c)
            words(x+w/2,y,f'{title} {n}',10.5,INK if c==LIGHT else 'white',True,'center')
            x+=w
        check(abs(x-.941)<1e-6,'three states')
    words(.058,.385,'半小时内上下两侧都没有触及的提醒，仍计入总数。',11.4,GRAY)
    line(.357)
    words(.058,.324,'03   第二组 P 的首触优势在最近半年消失',14,INK,True)
    words(.058,.289,'新判断 J 减原判断 O 的首触命中率，单位为百分点',10.8,GRAY)
    ax=fig.add_axes([.111,.137,.8,.131])
    ax.set_xlim(180,360)
    ax.set_ylim(-5.5,4.3)
    ax.set_yticks([-4,-2,0,2,4],labels=['−4','−2','0','+2','+4'])
    ax.set_xticks([180,210,240,270,300,330,360],labels=['3:00','3:30','4:00','4:30','5:00','5:30','6:00'])
    ax.tick_params(length=0,labelsize=10,pad=6,colors=GRAY)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.grid(axis='y',color=LIGHT,lw=.8)
    ax.set_axisbelow(True)
    ax.axhline(0,color=GRAY,lw=.9)
    for win,c,txt,loc in [('primary',TEAL,'主窗口',.106),('recent',RUST,'2026.06 至 11',.407)]:
        z=series[series.window==win].sort_values('lag')
        delta=100*(z.J-z.O)/z.n
        check(np.array_equal(z.lag,np.arange(180,361)) and z.n.nunique()==1 and
              (delta.min()>0 if win=='primary' else delta.max()<=0),'latency summary')
        ax.plot(z.lag,delta,color=c,lw=1.7)
        words(loc,.084,f'{txt}   {z.n.iloc[0]} 条',10.8,c,True)
    words(.942,.084,'延时（分:秒）',10.4,GRAY,False,'right')
    line(.061)
    words(.058,.034,'同一条提醒测 181 个接收秒。历史重复使用，实际通知延迟未知。来源   Binance Vision',9.5,GRAY)
    fig.savefig(out,metadata={'Software':'BTC Research'})
    plt.close(fig)


if __name__=='__main__':
    create(Path(sys.argv[1]))
