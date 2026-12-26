"""One static mobile research chart based on the audited CSVs, with a common zero baseline."""
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
import pandas as pd

ROOT=Path(__file__).resolve().parent
NAVY='#102841'
INK='#122B43'
GREEN='#006C60'
GREY='#496179'
STONE='#DCE5EA'
BG='#F5F8F9'
PAPER='#FFFFFF'
CLAY='#9E461D'
FONT_DIR=Path('/usr/share/fonts/opentype/noto')


def draw(path):
    assert not path.exists()
    fig=plt.figure(figsize=(8,12),dpi=170,facecolor=BG)
    ax=fig.add_axes([0,0,1,1])
    ax.set(xlim=(0,100),ylim=(150,0))
    ax.axis('off')
    def text(x,y,line,size=12,color=INK,bold=False,align='left'):
        face='Bold' if bold else 'Regular'
        fp=FontProperties(fname=FONT_DIR/f'NotoSansCJK-{face}.ttc',size=size)
        ax.text(x,y,line,color=color,ha=align,va='center',fontproperties=fp)
    def box(x,y,w,h,color):
        ax.add_patch(Rectangle((x,y),w,h,facecolor=color,edgecolor='none'))
    def line(y):
        ax.plot([6,94],[y,y],lw=.9,color=STONE)
    def row(folder,tag,side=0):
        x=pd.read_csv(ROOT/folder/'summary.csv')
        z=x[(x.rule==tag)&(x.delay==2)&(x.side==side)&(x.span=='full')]
        assert len(z)==1
        return z.iloc[0]
    m=row('results','M')
    c=row('cross-results','C')
    u=row('confirm-results','C')
    assert c.early_breakout==u.old_hit and u.n==u.old_hit+c.later_wrong
    r=pd.read_csv(ROOT/'confirm-results/ledger.csv.gz')
    g=r[(r.delay==2)&(r.C==1)]
    back=int((g.old_hit&~g.right).sum())
    save=int((~g.old_hit&g.right).sum())
    box(0,0,100,29,NAVY)
    text(6,5.6,'BTCUSDT   /   币安永续     +     历史回放',11,'#9ADBD3',True)
    text(94,5.6,'2023.12 — 2026.11',11,'#CCE0EE',False,'right')
    text(6,14.7,'等碰线确认后，方向还准吗？',24,PAPER,True)
    text(6,23,'四小时区间  ·  模拟送达延迟 2 分钟  ·  之后观察 30 分钟',12,'#DDE7EE')
    text(6,35,'01    先看全部观察提醒',15,GREEN,True)
    text(94,35,f'{c.right:.0f} / {c.n:.0f}  判对',12,INK,True,'right')
    text(6,41,f'顺着边界方向预报，整体正确率 {c.accuracy:.2%}。有 {u.n:.0f} 条在规定时间碰线。',11.6)
    z=[(c.before+c.too_soon,'太早碰线',CLAY),(u.n,'收到后 5 至 29 分钟碰线',GREEN),(c.never,'未碰线',GREY)]
    xx=6
    for count,label,color in z:
        length=88*count/c.n
        box(xx,45,length-.3,3.1,color)
        xx+=length
    for (count,label,color),pos in zip(z,[6,32,78]):
        text(pos,52.3,f'{count:.0f} 条',13.5,color,True)
        text(pos,56.6,label,10.3,GREY)
    line(61)
    text(6,67,f'02    同一批 {u.n:.0f} 条，换成当时能看到的价格',15,GREEN,True)
    for y,name,num,color in [(74,'事后筛选，再用最初的观察价',u.old_hit,CLAY),
                             (86.5,'等确认送达，从新价格重新计算',u.right,GREEN)]:
        text(6,y,name,12.5,INK,True)
        text(67,y,f'{num:.0f} / {u.n:.0f}',11.5,GREY,False,'right')
        box(6,y+3,62,3.6,STONE)
        box(6,y+3,62*num/u.n,3.6,color)
        text(94,y+2.9,f'{num/u.n:.2%}',21,color,True,'right')
    text(6,98.3,f'换价后 {back} 条由对转错，{save} 条由错转对。原先的 {u.old_hit/u.n:.2%} 事前无法识别。',11.1,GREY)
    line(103)
    text(6,109,'03    三种方法都没有达到 70%',15,GREEN,True)
    for label,x,align in [('评估方法',6,'left'),('月均条数',48,'right'),('方向正确率',71,'right'),('平均净幅',94,'right')]:
        text(x,115,label,11,GREY,False,align)
    for j,(label,r) in enumerate([('触线前选方向',m),('预报顺势穿线',c),('确认后再判断',u)]):
        y=120.5+j*5.8
        if j==2:
            box(4,y-2.6,92,5.5,'#E3F0ED')
        text(6,y,label,12,INK,j==2)
        text(48,y,f'{r.monthly:.2f}',12,INK,False,'right')
        text(71,y,f'{r.accuracy:.2%}',12,INK,True,'right')
        text(94,y,f'{r.net:.2f} bp',12,INK,False,'right')
    line(137)
    text(6,141.5,'未碰线也计入预报分母。确认按第一根触线分钟收盘后再等 2 分钟计算。',10.2,GREY)
    text(6,146,'成本按每端 7 bp 加资金费模拟，1 bp 为 0.01%。未实测推送或成交。',10.2,GREY)
    fig.savefig(path,metadata={'Software':'BTC Research'})
    plt.close(fig)


if __name__=='__main__':
    draw(Path(sys.argv[1]))
