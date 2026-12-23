"""Display the fixed 24-block BTCUSDT frequency and the paired receipt check on a common x-axis."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

ROOT = Path(__file__).resolve().parent
INK,BLUE,MUTED,GRID,TEAL,RED = '#152D40','#33669A','#516778','#DDE6EC','#008778','#B64621'
def style(size,bold=False):
    face = 'Bold' if bold else 'Regular'
    return FontProperties(fname='/usr/share/fonts/opentype/noto/NotoSansCJK-'+face+'.ttc',size=size)


def make(out):
    a = pd.read_csv(ROOT/'results/blocks.csv').query('delay==89 & year in [2024,2025]').sort_values(['year','block'])
    assert len(a)==24 and a.n.sum()==507 and (a.days==30).all()
    fig = plt.figure(figsize=(12,8.2),dpi=155,facecolor='#FAFCFC')
    def text(x,y,value,size=12,c=INK,bold=False,ha='left'):
        fig.text(x,y,value,fontproperties=style(size,bold),color=c,ha=ha,va='center')
    text(.058,.944,'V23   /   BTCUSDT 永续  ·  720 天历史模拟',13,TEAL,True)
    text(.058,.872,'每 30 天的提醒次数与方向准确率',24,INK,True)
    text(.058,.805,f'平均 {a.n.mean():.1f} 条     ·     {(a.n>=20).sum()} / 24 段达到 20 条     ·     总体方向准确率 {a.right.sum()/a.n.sum():.1%}',14)
    text(.068,.731,'提醒次数',13,INK,True)
    text(.62,.731,'●  多头',12,TEAL,True)
    text(.72,.731,'●  空头',12,BLUE,True)
    text(.82,.731,'--  目标 20 条',12,RED)
    text(.068,.415,'方向准确率',13,INK,True)
    both = (a.n.ge(20)&a.acc.ge(.7)).sum()
    text(.38,.415,f'两个目标同时达到的区间有 {both} 个',12,MUTED)
    text(.82,.415,'--  目标 70%',12,RED)
    x = np.r_[np.arange(12),np.arange(13,25)]
    top = fig.add_axes([.08,.479,.88,.215])
    bot = fig.add_axes([.08,.162,.88,.209])
    for ax in [top,bot]:
        ax.set_facecolor('#FAFCFC')
        ax.set_xlim(-.8,24.8)
        ax.tick_params(length=0,labelsize=10,colors=MUTED,pad=6)
        ax.set_axisbelow(True)
        ax.grid(axis='y',color=GRID)
        ax.spines[:].set_visible(False)
        ax.axvline(12,color='#BFCDD6',ls=':',lw=1)
    top.set_ylim(0,33)
    top.set_yticks([0,10,20,30])
    top.set_xticks([])
    top.bar(x,a.nlong,width=.70,color=TEAL)
    top.bar(x,a.nshort,bottom=a.nlong,width=.70,color=BLUE)
    top.axhline(20,color=RED,ls=(0,(4,3)),lw=1.5)
    for j,n in zip(x,a.n):
        top.text(j,max(n+.9,21.0) if n>=18 else n+.9,str(n),ha='center',fontsize=10,color=INK,weight='bold')
    bot.set_ylim(0,102)
    bot.set_yticks([0,25,50,70,100],labels=['0%','25%','50%','70%','100%'])
    bot.set_xticks(x,a.block)
    bot.axhline(70,color=RED,ls=(0,(4,3)),lw=1.5)
    for sl in [slice(0,12),slice(12,24)]:
        bot.plot(x[sl],a.acc.values[sl]*100,lw=1.7,marker='o',ms=6,color=INK,zorder=4)
    text(.295,.093,'2024.09.17 起的 12 个区间',11,MUTED,ha='center')
    text(.741,.093,'2025.09.17 起的 12 个区间',11,MUTED,ha='center')
    text(.058,.038,'每段 30 天。五分钟收盘后 89 秒模拟送达，按两端首笔公开聚合成交判断 15 分钟方向。仅供研究。',10,MUTED)
    fig.savefig(out,metadata={'Software':'V23 research'})
    plt.close(fig)


if __name__=='__main__':
    make(Path(sys.argv[1]))
