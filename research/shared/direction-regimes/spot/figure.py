"""Render the static two-cohort research comparison from the published result rows."""
from pathlib import Path
import sys

import matplotlib as mpl
mpl.use('Agg')
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
import pandas as pd
from spot.tables import ALT, QUALITY
from spot.transfer.evaluate import wilson

NAVY = '#0B2D42'
GREEN = '#006B66'
GRAY = '#4D6574'
LINE = '#D3DFE5'
LIGHT = '#F2F7F8'
ORANGE = '#AE4A19'
FONTS = Path('/usr/share/fonts/opentype/noto')


def render(out):
    if out.exists():
        raise FileExistsError(out)
    mpl.rcParams['axes.unicode_minus'] = False
    fonts = {w:FontProperties(fname=str(FONTS/('NotoSansCJK-'+w+'.ttc'))) for w in ('Regular','Bold')}
    fig = Figure(figsize=(9,10.8), dpi=155, facecolor='white')
    canvas = fig.add_axes([0,0,1,1])
    canvas.set_xlim(0,1)
    canvas.set_ylim(0,1)
    canvas.axis('off')

    def text(x,y,label,size=12,ink=NAVY,bold=False,align='left'):
        canvas.text(x,y,label,ha=align,va='center',fontsize=size,color=ink,
                    fontproperties=fonts['Bold' if bold else 'Regular'])

    def line(x0,x1,y,c=LINE,weight=1):
        canvas.plot([x0,x1],[y,y],color=c,lw=weight,solid_capstyle='round',zorder=1)

    def axis(y0,y1):
        for p in (0,25,50,70,100):
            x = 0.255 + p*.005
            hit = p==70
            canvas.plot([x,x],[y0,y1],linestyle='--' if hit else '-',color=ORANGE if hit else LINE,
                        lw=1.25 if hit else .75,zorder=1)
            text(x,y1+.018,'目标 70%' if hit else f'{p}%',10,ORANGE if hit else GRAY,hit,'center')
        text(.942,y1+.018,'判对 / 总数',10,GRAY,False,'right')

    def dot(y,title,a,n,lower,upper,color):
        text(.059,y,title,13,NAVY,True)
        if n:
            x = .255+.50*a/n
            line(.255+.5*lower,.255+.5*upper,y,color,2.2)
            canvas.scatter([x],[y],s=113,facecolor=color,edgecolor='white',linewidth=1.4,zorder=4)
            text(.942,y+.009,f'{100*a/n:.1f}%',15,color,True,'right')
            text(.942,y-.014,f'{int(a)} / {int(n)}',10,GRAY,False,'right')
        else:
            text(.942,y,'无样本',12,GRAY,False,'right')

    canvas.axhspan(.853,1,color=NAVY)
    text(.059,.961,'BTCUSDT   /   币安永续     ·     历史模拟',11,'#9DE1D5',True)
    text(.059,.914,'送达后 30 分钟，方向判对了几次？',24,'white',True)
    text(.059,.875,'2024 年 12 月至 2026 年 11 月    |    基准时刻后 180 秒开始计分',11,'#DFEBF0')
    text(.059,.812,'01    同一批 492 条提醒，比较三种方向判断',16,NAVY,True)
    text(.059,.777,'仅使用成交笔数模型筛出的时点。每条横线为按整月重抽得到的 95% 区间。',11,GRAY)
    axis(.515,.716)
    q = pd.read_csv(QUALITY/'summary.csv').query("reference=='any' and lag==180 and side=='all'").set_index('model')
    intervals = pd.read_csv(QUALITY/'stability.csv').query('lag==180').set_index('model')
    for i,(k,title) in enumerate([('G_on_B','G  原方向'),('A_on_B','A  永续量价'),('B_on_B','B  加入笔数')]):
        dot(.684-i*.067,title,q.at[k,'right'],q.at[k,'n'],intervals.at[k,'low'],
            intervals.at[k,'high'],GREEN if i<2 else NAVY)
    line(.059,.942,.485)
    text(.059,.449,'02    原方向看空、笔数改多时，保留空向',16,NAVY,True)
    text(.059,.415,'原组在看过结果后才被选出。换到第 15 和 45 分钟重新检验，横线为 Wilson 95% 区间。',10.6,GRAY)
    axis(.151,.355)
    orig = pd.read_csv(ALT/'original.csv').query("group=='short_to_long'")
    a,n = orig.correct_180.sum(),len(orig)
    dot(.321,'原时点分歧',a,n,*wilson(a,n),ORANGE)
    alt = pd.read_csv(ALT/'summary.csv').query("reference=='any' and lag==180 and side=='all' and sample=='all'")
    for i,(k,name) in enumerate([('F','新时点分歧'),('short_rest','其余看空')]):
        r = alt[alt.model==k].iloc[0]
        dot(.254-i*.067,name,r.right,r.n,r.lo,r.hi,GREEN if not i else NAVY)
    canvas.axhspan(0,.119,color=LIGHT)
    text(.059,.086,'两组使用相同的历史月份，提醒时点不同。不能合并或视作独立前瞻。',11,NAVY,True)
    text(.059,.052,'价格取计划时刻后 10 秒内首笔公开成交。方向命中未扣成本。详见逐条表与样本说明。',10.5,GRAY)
    text(.059,.022,'BTC RESEARCH     /     RG05–09',9,GRAY,True)
    fig.savefig(out,dpi=155,metadata={'Software':'BTC Research'})


if __name__=='__main__':
    render(Path(sys.argv[1]))
