"""Static monthly evidence plot. Read only the two registered score tables."""
import os
import sys
from pathlib import Path
import warnings
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
from matplotlib.patches import Rectangle
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parents[1]
INK='#132F3D'
SOFT='#4C6470'
TEAL='#006F65'
LIGHT='#D5E2E1'
WHITE='#FFFFFF'
WARM='#A74519'


def face(bold=False):
    file='NotoSansCJK-'+('Bold' if bold else 'Regular')+'.ttc'
    return fm.FontProperties(fname=str(Path(os.environ.get('CJK_DIR','/usr/share/fonts/opentype/noto'))/file))


def create(out):
    warnings.filterwarnings('error',message='Glyph .*')
    p=pd.read_csv(HERE/'price/results/monthly.csv.gz').query("lag==180 and model=='P' and side=='all'")
    s=pd.read_csv(HERE/'price/results/summary.csv').query("lag==180 and side=='all' and reference=='any'").set_index('model')
    passed=(p.n>=20)&(p.rate>=.70)
    if len(p)!=30 or int(passed.sum())!=0 or int(p.right.sum())!=410:
        raise ValueError('study changed')
    fig=plt.figure(figsize=(9.2,11.1),dpi=150,facecolor=WHITE)
    def text(x,y,caption,size,color=INK,bold=False,ha='left'):
        fig.text(x,y,caption,fontsize=size,fontproperties=face(bold),color=color,ha=ha,va='center')
    def line(y,tone=LIGHT):
        fig.add_artist(plt.Line2D([.061,.941],[y,y],lw=1.1,color=tone,transform=fig.transFigure))
    text(.061,.955,'BTCUSDT   /   币安永续      •      历史模拟',12,TEAL,True)
    text(.94,.955,'2023.12 — 2026.05     UTC',11,SOFT,False,'right')
    line(.931)
    text(.061,.89,'30 个月里，没有一个月同时达标',25,INK,True)
    text(.061,.846,'量价模型 P 的月度表现。右上角同时满足每月 20 条和 70% 两项目标。',12,SOFT)
    ax=fig.add_axes([.127,.442,.79,.326])
    ax.set_xlim(0,60)
    ax.set_ylim(20,90)
    ax.add_patch(Rectangle((20,70),40,20,facecolor='#E6F5EF',linewidth=0,zorder=0))
    ax.set_xticks(range(0,61,10))
    ax.set_yticks(range(20,91,10),labels=[f'{z}%' for z in range(20,91,10)])
    ax.tick_params(labelsize=10,length=0,pad=7,colors=SOFT)
    for a in ax.spines.values():
        a.set_visible(False)
    ax.grid(color='#DFE8EA',linewidth=.6,axis='y',zorder=0)
    ax.set_axisbelow(True)
    ax.axhline(70,color=TEAL,linestyle=(0,(4,3)),lw=1.1)
    ax.axvline(20,color=TEAL,linestyle=(0,(4,3)),lw=1.1)
    ax.text(40,80,'月内同时达标    0 个月',fontsize=13,color=TEAL,fontproperties=face(True),ha='center',va='center')
    ax.text(0,94,'方向准确率',fontsize=11,color=SOFT,fontproperties=face())
    ax.set_xlabel('当月模拟提醒数（条）',labelpad=9,fontsize=11,fontproperties=face(),color=SOFT)
    best=p.loc[p.rate.idxmax()]
    other=p[p.month!=best.month]
    ax.scatter(other.n,other.rate*100,s=56,edgecolors='white',linewidth=1.2,facecolors=INK,alpha=.86,zorder=3)
    ax.scatter(best.n,100*best.rate,s=100,edgecolors='white',linewidth=1.2,facecolors=WARM,zorder=5)
    ax.annotate('2026 年 3 月\n19 条中对 15 条',(best.n,100*best.rate),xytext=(2,80),ha='left',va='center',
                arrowprops={'arrowstyle':'-','color':WARM,'lw':.9},fontsize=10.5,fontproperties=face(True),color=WARM)
    repeat=p[p.duplicated(['n','right'],keep=False)]
    if len(repeat)!=2:
        raise ValueError('unexpected overlap')
    v=repeat.iloc[0]
    ax.scatter(v.n,100*v.rate,s=115,edgecolors=INK,lw=1.0,facecolors='none',zorder=4)
    ax.annotate('2 个月重合',(v.n,100*v.rate),xytext=(17,46),ha='right',va='center',
                arrowprops={'arrowstyle':'-','color':SOFT,'lw':.9},fontsize=10,fontproperties=face(),color=SOFT)
    peak=p.loc[p.n.idxmax()]
    ax.annotate('52 条中对 27 条',(peak.n,100*peak.rate),xytext=(55,38),ha='right',va='center',
                arrowprops={'arrowstyle':'-','color':SOFT,'lw':.9},fontsize=10.5,fontproperties=face(),color=SOFT)
    text(.061,.345,'全部月份合并后，方向对了多少次',16,INK,True)
    text(.941,.344,'模拟 3 分钟收到',10.5,SOFT,False,'right')
    labels=['判断方法','月均条数','方向对 / 总数','准确率','严格提前对']
    cols=[.066,.422,.628,.785,.932]
    for j,title in enumerate(labels):
        text(cols[j],.305,title,10.5,SOFT,True,'left' if j==0 else 'right')
    line(.284)
    for i,(k,name) in enumerate([('P','P   量价'),('J','J   多看一分钟改向'),('Q','Q   二次确认后筛选'),('up','固定看多，沿用 P 时点')]):
        a=s.loc[k]
        vals=[name,f'{a.n/30:.1f}',f'{int(a.right)} / {int(a.n)}',f'{a.rate:.2%}',f'{int(a.early)}']
        for j,z in enumerate(vals):
            text(cols[j],.263-i*.042,z,11.5,TEAL if i==0 else INK,i==0,'left' if j==0 else 'right')
        line(.242-i*.042)
    text(.062,.087,'方向按收到后 30 分钟的首笔价变化计算。严格提前还要求收到前未触线，',10.5,SOFT)
    text(.062,.064,'收到后第 5 至不足 30 分钟才首次触及同向 20 基点。历史模拟不代表真实成交。',10.5,SOFT)
    text(.062,.03,'资料    Binance Vision     /     sin199/btc-v18     /     RG13',9,SOFT)
    fig.savefig(out,dpi=150,metadata={'Software':'BTC Research'})
    plt.close(fig)


if __name__=='__main__':
    create(Path(sys.argv[1]))
