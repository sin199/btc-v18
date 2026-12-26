"""Static figure from the locked 89-second Beijing calendar table."""
import csv
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
from matplotlib import pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle

ROOT = Path(__file__).resolve().parent
with (ROOT/'results/calendar.csv').open() as f:
    rows = [r for r in csv.DictReader(f) if r['method']=='gate' and r['delay']=='89']
points = [(r['month_bj'],int(r['n']),int(r['right'])) for r in rows]
assert len(set(x[0] for x in points))==len(points)==22
assert sum(n>=20 for _,n,h in points)==11 and max(n for _,n,h in points)==32
assert sum(10*h>=7*n for _,n,h in points)==3
assert [m for m,n,h in points if n>=20 and 10*h>=7*n]==['2024-12']

fonts = Path('/usr/share/fonts/opentype/noto')
def face(weight):
    return FontProperties(fname=fonts/f'NotoSansCJK-{weight}.ttc')
ink, muted, line = '#142f48','#48617a','#e6eef4'
blue, green, pale = '#4279a4','#00695d','#dff4ed'
fig = plt.figure(figsize=(8.8,11.2),dpi=164,facecolor='white')
ax = fig.add_axes([0,0,1,1],xlim=(0,880),ylim=(1120,0))
ax.axis('off')
def label(x,y,text,size=11,colour=ink,align='left',bold=False):
    ax.text(x,y,text,va='center',ha=align,color=colour,fontproperties=face('Bold' if bold else 'Regular'),
            fontsize=size,zorder=4)
def bar(x,y,w,h,c):
    ax.add_patch(Rectangle((x,y-h/2),w,h,color=c,linewidth=0,zorder=1))
label(35,34,'BTCUSDT   /   V23    +    89 秒模拟送达    ·    北京时间',11,green,bold=True)
label(35,82,'22 个完整月中，只有 1 个月同时达标',21,bold=True)
label(35,126,'11 个月至少 20 条，3 个月方向正确率达到 70%。两项都达到的是 2024 年 12 月。',11.1,muted)
ax.plot([35,845],[154]*2,color=line)
label(35,182,'月份',11,bold=True)
label(157,182,'信号数',11,bold=True)
label(312,182,'20 条',10,green,'center',True)
label(462,182,'方向正确率',11,bold=True)
label(651,182,'70%',10,green,'center',True)
label(841,182,'正确/总数',11,ink,'right',True)
for i,(month,n,hit) in enumerate(points):
    y = 221+35*i+(16 if i>=11 else 0)
    a,b = n>=20,hit*10>=7*n
    if a and b:
        bar(22,y,836,34,pale)
    if i==11:
        ax.plot([35,845],[y-25]*2,lw=1,color='#c2d2df')
    label(35,y,month,11,green if a and b else ink,bold=a and b)
    for x,total,w,ok in [(157,248,n*7.75,a),(462,270,270*hit/n,b)]:
        bar(x,y,total,9,line)
        bar(x,y,w,9,green if ok else blue)
    label(439,y,str(n),11,green if a else ink,'right',a)
    label(785,y,f'{100*hit/n:.1f}%',10.8,green if b else ink,'right',b)
    label(841,y,f'{hit}/{n}',10.1,muted,'right')
for x in [312,651]:
    for y1,y2 in [(202,588),(605,991)]:
        ax.plot([x,x],[y1,y2],color=ink,lw=.95,linestyle=(0,(2,2)),zorder=2)
ax.plot([35,845],[1006]*2,color=line)
label(35,1037,'虚线标出目标，绿色条表示单项达标。信号数按 0 至 32 条绘制，正确率按 0 至 100% 绘制。',10,muted)
label(35,1066,'五分钟收盘后 89 秒取首笔公开成交，15 分钟后判方向。主段各年九月资料不完整，未纳入。',10,muted)
label(35,1094,'币安 BTCUSDT 永续    /    历史模拟    /    方向正确率不代表交易胜率',9.6,green)
with Path(sys.argv[1]).open('xb') as out:
    fig.savefig(out,format='png',metadata={'Software':'V23 calendar comparison'})
