"""Render a single static Chinese research figure from the locked interval and receipt tables."""
from pathlib import Path
import sys

import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
import pandas as pd

ROOT=Path(__file__).resolve().parent
INK='#112F43'
PALE='#F4F7F6'
TEAL='#08796E'
SOFT='#4B6673'
GRID='#CCDBDB'
RED='#AC4C32'
WHITE='#FFFFFF'


def draw(path):
    if path.exists():
        raise FileExistsError(path)
    source=ROOT/'clock_result'
    tab=pd.read_csv(source/'summary.csv')
    shift=pd.read_csv(source/'latency.csv').query('side==0').set_index('span')
    robust=pd.read_csv(source/'robust.csv').query('side==0').set_index('span')
    def fetch(span='full',direction=0,group='all',lag=89):
        match=tab[(tab.span==span)&(tab.side==direction)&(tab.group==group)&(tab.clock==lag)]
        assert len(match)==1
        return match.iloc[0]
    full=fetch()
    kept=fetch(group='kept')
    missed=fetch(group='skipped')
    fonts=Path('/usr/share/fonts/opentype/noto')
    fig=plt.figure(figsize=(8.4,12.0),facecolor=PALE,dpi=170)
    ax=fig.add_axes([0,0,1,1])
    ax.set_xlim(0,100)
    ax.set_ylim(144,0)
    ax.axis('off')
    def text(x,y,s,size=12,col=INK,bold=False,align='left'):
        style='Bold' if bold else 'Regular'
        fp=FontProperties(fname=fonts/f'NotoSansCJK-{style}.ttc',size=size)
        ax.text(x,y,s,color=col,ha=align,va='center',fontproperties=fp)
    def box(x,y,width,height,c):
        ax.add_patch(Rectangle((x,y),width,height,facecolor=c,edgecolor='none'))
    def line(x1,x2,y,colour=GRID):
        ax.plot([x1,x2],[y,y],lw=.9,c=colour)
    box(0,0,100,36,INK)
    text(5,4.2,'BTCUSDT    /    币安永续     ·     2023.12 — 2026.11',11,'#AADCD4',True)
    text(95,4.2,'历史模拟',11,WHITE,False,'right')
    text(5,11.1,'同一条提醒，晚 74 秒看到会怎样？',23,WHITE,True)
    text(5,17,'原模型 S  ·  延迟 89 秒取首笔，再看 30 分钟后的涨跌',12,'#D5E1E6')
    for x,s,title in [(5,0,'全部'),(37,1,'看多'),(68,-1,'看空')]:
        r=fetch(direction=s)
        text(x,24.4,f'{r.accuracy:.2%}',22,WHITE,True)
        text(x,30.7,f'{title}   {r.right:,} / {r.n:,}',12,'#D5E1E6')
    text(5,40.5,'01   同一批可核价的提醒，分段比较',15,INK,True)
    text(5,45,'每一行只用两次都能核价的样本。横轴为方向准确率。',11,SOFT)
    for x,lab,c in [(57,'15 秒',TEAL),(70,'89 秒',RED)]:
        ax.scatter([x],[49.5],s=55,c=c,zorder=3)
        text(x+2,49.5,lab,10,c,True)
    left,right=28,83
    def pos(rate):
        return left+(rate-.40)/.30*(right-left)
    for tick in [40,45,50,55,60,65,70]:
        x=pos(tick/100)
        ax.plot([x,x],[53,77],color=GRID if tick!=70 else RED,lw=.7,linestyle='--' if tick in (50,70) else '-')
        text(x,79.4,f'{tick}%',9,SOFT if tick!=70 else RED,False,'center')
    text(95,49.5,'变化',10,SOFT,True,'right')
    for y,k,key in [(56,'前两年','prior'),(64.3,'末年','published_year'),(72.6,'三年合计','full')]:
        r=shift.loc[key]
        text(5,y-1.1,k,12,INK,True)
        text(5,y+1.9,f'配对 {int(r.paired):,} 条',9.8,SOFT)
        a=pos(r.acc15)
        b=pos(r.acc89)
        ax.plot([a,b],[y,y],lw=2.4,c=SOFT,zorder=2)
        for j,c,frac in [(a,TEAL,r.acc15),(b,RED,r.acc89)]:
            ax.scatter([j],[y],s=79,edgecolors=PALE,linewidths=1.2,c=c,zorder=3)
            text(j,y+(-2.3 if c==TEAL else 2.3),f'{frac:.1%}',10,c,True,'center')
        text(95,y,f'{r.delta*100:+.2f}',12,RED if r.delta<0 else TEAL,True,'right')
    text(5,82.8,'右列为 89 秒减 15 秒，单位为百分点。目标为 70%。',10,SOFT)
    box(3,86.5,94,31.5,WHITE)
    text(5,91,'02   首分钟已顺向走出 0.05%，取消后怎样？',14.2,INK,True)
    for x,head in [(5,'清单'),(34,'月均'),(54,'正确 / 提醒'),(75,'准确率'),(94,'平均净幅')]:
        text(x,96,head,10,SOFT,True,'left' if x==5 else 'right')
    line(5,94,98.2)
    for y,label,r in [(101.2,'原提醒',full),(106.2,'保留',kept),(111.2,'取消',missed)]:
        text(5,y,label,11.5,INK,True)
        for x,txt in [(34,f'{r.monthly:.2f}'),(54,f'{r.right:,} / {r.n:,}'),(75,f'{r.accuracy:.2%}'),(94,f'{r.net:+.2f} bp')]:
            text(x,y,txt,11.2,INK if x!=94 or r.net>=0 else RED,False,'right')
    text(5,115.5,'三年均按 89 秒核价，未重新挑选方向。',9.8,SOFT)
    a=robust.loc['full']
    text(5,123.2,'03   四个延迟时点都判对的有多少？',14,INK,True)
    text(5,128.2,f'15、45、75、89 秒均判对 {int(a.all_right):,} 条，均同向达到 5 bp 的有 {int(a.all_five):,} 条。',11.2,TEAL,True)
    line(5,95,132.2)
    text(5,135.6,f'原提醒有 {int(full.unknown)} 条在 89 秒无法核价，缺价与平价均未计对。每端 7 bp，另计资金费。',10,SOFT)
    text(5,140,'币安公开单笔成交   ·   1 bp = 0.01%   ·   送达时间为假设   ·   无真实交易',10,SOFT)
    fig.savefig(path,dpi=170,metadata={'Software':'BTC Research'})
    plt.close(fig)


if __name__=='__main__':
    draw(Path(sys.argv[1]))
