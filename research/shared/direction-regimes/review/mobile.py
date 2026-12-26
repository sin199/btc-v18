"""Static research figure from the locked, measured screen. No external reporting services."""
import os
from pathlib import Path
import sys
import matplotlib
matplotlib.use('Agg')
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parents[1]
GRAY,INK,DARK = '#4C6170','#142D40','#102A3C'
TEAL,AMBER,BLUE = '#006F68','#AD5319','#365E83'
FONT = Path(os.environ.get('RG_FONT_DIR','/usr/share/fonts/opentype/noto'))


def font(bold=False):
    return FontProperties(fname=FONT/('NotoSansCJK-'+('Bold' if bold else 'Regular')+'.ttc'))


def plot(target):
    W,H = 1200,1590
    f = Figure(figsize=(10,H/120),dpi=120,facecolor='#FFFFFF')
    def label(x,y,msg,sz=30,color=INK,bold=False,align='left'):
        f.text(x/W,1-y/H,msg,fontproperties=font(bold),fontsize=sz*.60,color=color,
               ha=align,va='center')
    def box(x,y,w,h,col):
        f.add_artist(Rectangle((x/W,1-(y+h)/H),w/W,h/H,transform=f.transFigure,
                                  facecolor=col,edgecolor='none',zorder=-1))
    src = BASE/'delivery/screen_results'
    a = pd.read_csv(src/'summary.csv')
    b = pd.read_csv(src/'monthly.csv').query('rule=="screen"')
    chosen = a.query('rule=="screen" and lag==2').set_index('side')
    total = chosen.loc['all']
    assert b.n.sum()==total.n==737 and b.hit2.sum()==total.good==425
    box(0,0,W,246,DARK)
    label(58,52,'BTCUSDT    /    币安永续    /    历史模拟',29,'#9DDBCF',True)
    label(1140,52,'2023.12 — 2026.11  ·  UTC',26,'#D0E1ED',False,'right')
    label(56,133,'月均 20.47 条，方向准确率未达 70%',49,'white',True)
    label(58,205,'假设提醒延迟 2 分钟到达，比较收到时和 30 分钟后的开盘价。',29,'#DFEAF1')
    for j,(k,desc) in enumerate([('all','全部提醒'),('long','看多'),('short','看空')]):
        r = chosen.loc[k]
        x = [62,445,807][j]
        label(x,301,desc,30,GRAY)
        label(x,367,f'{r.acc:.2%}',63,TEAL if not j else INK,True)
        label(x,428,f'{int(r.good)} / {int(r.n)} 条判对',27,GRAY)
    box(58,486,1084,2,'#CFDADF')
    label(58,548,'36 个月中，只有 1 个月同时达到两项要求',40,INK,True)
    label(58,605,'每点代表一个月，同值重叠。每月 6 至 43 条，19 个月有至少 20 条。',30,GRAY)
    ax = f.add_axes([122/W,1-1076/H,992/W,388/H])
    ax.set_xlim(0,46)
    ax.set_ylim(14,90)
    ax.add_patch(Rectangle((20,70),26,20,facecolor='#E8F6F2',edgecolor='none'))
    ax.set_yticks([20,40,60,70,80],labels=['20%','40%','60%','70%','80%'])
    ax.set_xticks([0,10,20,30,40])
    ax.grid(axis='y',color='#DCE4E7',linewidth=.9,zorder=0)
    ax.axhline(70,ls='--',lw=1.5,color=TEAL)
    ax.axvline(20,ls='--',lw=1.5,color=TEAL)
    for which in ['top','right','left']:
        ax.spines[which].set_visible(False)
    ax.spines['bottom'].set_color('#99B0B8')
    ax.tick_params(labelsize=15,colors=GRAY,length=0,pad=7)
    ok = (b.n>=20)&(b.hit2*10>=7*b.n)
    assert ok.sum()==1 and b[ok].month.item()=='2024-06'
    ax.scatter(b.n,b.hit2/b.n*100,c=np.where(ok,TEAL,BLUE),alpha=.85,s=np.where(ok,150,70),
               edgecolors='white',linewidths=.7,zorder=3)
    ax.text(32.9,81.7,'2024 年 6 月  ·  21 / 30',color=TEAL,ha='center',va='center',
            fontproperties=font(True),fontsize=16)
    ax.plot([30,30],[72,78],color=TEAL,lw=1.3)
    label(58,660,'方向准确率',25,GRAY)
    label(1120,1147,'每月提醒数（条）',25,GRAY,False,'right')
    box(58,1195,1084,242,'#F0F5F7')
    label(85,1245,'筛掉 190 条，准确率只提高 0.38 个百分点',36,INK,True)
    label(85,1302,'被删的 190 条中，106 条原本正确，84 条错误。',30,GRAY)
    label(85,1350,f'延迟 2 分钟和 5 分钟都对的有 {int(total.both)} 条，占 {total.both/total.n:.2%}。',30,GRAY)
    label(85,1398,f'计入单边 7 基点成本和资金费后，30 分钟平均净变动 {total.net_bp:.2f} 基点。',28,GRAY)
    label(58,1492,'数据来自币安公开归档。历史区间已多次使用，结果不代表未来表现。',27,GRAY)
    label(58,1546,'sin199 / btc-v18     ·     RG03     ·     仅模拟，未发送提醒或下单',25,GRAY)
    f.savefig(target,dpi=120,metadata={'Software':'BTC research'})


if __name__=='__main__':
    plot(Path(sys.argv[1]))
