"""One static scientific figure with fixed denominators and receipt-time curves."""
from pathlib import Path
import sys
import warnings
import matplotlib
matplotlib.use('Agg')
from matplotlib.patches import Rectangle
import matplotlib.pyplot as plt
import pandas as pd
import numpy as np
from near.review.chart import face
from premium.files import check
from ..gate import ROOT,verify

INK='#133345'
TEAL='#007366'
HOT='#A8411E'
PALE='#ECF4F5'
SUB='#466071'
LINE='#D6E3E7'


def create(out):
    verify('RESULTS','AUDIT')
    warnings.filterwarnings('error',message='Glyph .*')
    check(not out.exists(),'existing chart')
    table=pd.read_csv(ROOT/'results/summary.csv').query(
        "window=='primary' and side=='all'").set_index(['method','lag'])
    t=pd.read_csv(ROOT/'results/seconds.csv.gz').query("window=='primary'")
    w,h=[table.loc[(k,180)] for k in ['W','H']]
    slow=table.loc[('W',360)]
    q=t.assign(rate=t.right/t.n).pivot(index='lag',columns='method',values='rate')
    check(len(q)==181 and (q.W<q.H).all() and w.launch==w.early_both+w.wrong_launch,'data statement')
    f=plt.figure(figsize=(8.4,12.0),dpi=158,facecolor='#FFFFFF')
    def text(x,y,s,fs=11,c=INK,bold=False,align='left'):
        return f.text(x,y,s,fontsize=fs,color=c,fontproperties=face(bold),ha=align,va='center')
    def rect(x,y,width,height,c):
        f.add_artist(Rectangle((x,y),width,height,facecolor=c,linewidth=0,transform=f.transFigure,zorder=0))
    def line(y):
        rect(.057,y,.886,.0012,LINE)
    text(.057,.965,'BTCUSDT   /   币安永续     •     历史模拟',11.6,TEAL,True)
    text(.943,.965,'RG16    /    2023.12 — 2026.05',11.1,SUB,True,'right')
    line(.944)
    text(.055,.906,'筛出了波动，方向准确率仍低于旧判断',21.8,INK,True)
    text(.058,.868,'两组候选保留原多空方向，只改变提醒时机。每条从模拟收到起观察 30 分钟。',11.5,SUB)
    for i,(label,number,info,color) in enumerate([
          ('新筛选 W   /   月均',f'{w.n/30:.1f} 条',f'30 个月共 {int(w.n)} 条',INK),
          ('3 分钟收到   /   方向',f'{w.right_rate:.2%}',f'{int(w.right)} / {int(w.n)} 条',HOT),
          ('6 分钟收到   /   方向',f'{slow.right_rate:.2%}',f'{int(slow.right)} / {int(w.n)} 条',HOT)]):
        x=.057+i*.3
        rect(x,.749,.286,.094,PALE)
        text(x+.014,.821,label,10.9,SUB)
        text(x+.014,.790,number,18,color,True)
        text(x+.014,.764,info,10.3,SUB)
    text(.057,.711,'01   有足够波动，不代表能提前判对多空',14.3,INK,True)
    cols=[.058,.375,.558,.754,.938]
    for i,label in enumerate(['时点选择','条数','两档都触线','有提前机会','提前且判对']):
        text(cols[i],.674,label,11,SUB,False,'right' if i else 'left')
    line(.656)
    for j,(m,label,tone) in enumerate([('U','合并后不筛 U',INK),('W','筛启动时机 W',TEAL),('H','只用旧主组 H',INK)]):
        r=table.loc[(m,180)]
        y=.635-j*.036
        if m=='W':
            rect(.057,y-.017,.886,.034,PALE)
        for i,num in enumerate([label,str(int(r.n)),f'{r.activity_rate:.2%}',f'{r.launch_rate:.2%}',
                                f'{r.early_both_rate:.2%}']):
            text(cols[i],y,num,11.6,tone,m=='W','right' if i else 'left')
    text(.058,.523,'每列都以该方法全部提醒为分母。触线指收到后先走出上方或下方 0.20%。',10.7,SUB)
    text(.058,.494,'提前机会还需收到前未触线，收到至少 5 分钟后才首触，且两档首触与终点都同向。',10.3,SUB)
    rect(.057,.424,.886,.047,INK)
    text(.073,.448,f'W 的 {int(w.launch)} 次提前机会',11.8,'white',True)
    text(.445,.448,f'{int(w.early_both)} 次判对',11.8,'#8CE6D4',True)
    text(.663,.448,f'{int(w.wrong_launch)} 次判反',11.8,'#FFCFB7',True)
    text(.928,.448,f'{w.direction_if_launch:.2%}',11.8,'white',True,'right')
    text(.057,.384,'02   方向准确率随模拟接收时间变化',14.3,INK,True)
    text(.94,.384,'目标 70%',11.8,HOT,True,'right')
    text(.058,.349,'旧主组 H',11.2,TEAL,True)
    text(.284,.349,'新筛选 W',11.2,HOT,True)
    text(.942,.349,'181 个接收秒中，W 均低于 H',10.8,SUB,False,'right')
    ax=f.add_axes([.136,.157,.783,.163])
    ax.set_xlim(180,360)
    ax.set_ylim(52,61)
    ax.set_xticks(np.arange(180,361,30),labels=['3:00','3:30','4:00','4:30','5:00','5:30','6:00'])
    ax.set_yticks([52,54,56,58,60],labels=['52%','54%','56%','58%','60%'])
    ax.tick_params(length=0,pad=6,colors=SUB,labelsize=10.2)
    ax.grid(color=LINE,axis='y',linewidth=.7)
    ax.set_axisbelow(True)
    for edge in ax.spines.values():
        edge.set_visible(False)
    for k,c in [('H',TEAL),('W',HOT)]:
        y=q[k]*100
        check(y.between(52,61).all(),'fixed plot bounds')
        ax.plot(q.index,y,color=c,lw=1.8)
        ax.scatter([180,360],y.loc[[180,360]],s=24,color=c,clip_on=False,zorder=4)
    text(.058,.099,f'H 在两端分别为 {h.right_rate:.2%} 和 {table.loc[("H",360)].right_rate:.2%}。',11,TEAL,True)
    text(.942,.099,'横轴为锚点后经过的时间（分:秒）',10.3,SUB,False,'right')
    line(.074)
    text(.058,.051,'每个接收秒都复用同一批提醒，不能当作新增样本。真实送达和成交价格未知。',10,SUB)
    text(.058,.028,'数据   Binance Vision 公开逐笔及分钟档案    /    仅为重复使用的历史检验',9.5,SUB)
    f.savefig(out,metadata={'Software':'BTC Research'})
    plt.close(f)


if __name__=='__main__':
    create(Path(sys.argv[1]))
