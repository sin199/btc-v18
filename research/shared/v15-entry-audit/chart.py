"""Mobile-readable report figure for the two distinct questions."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from matplotlib import pyplot as plt
import matplotlib.ticker as ticker

R = Path(__file__).resolve().parent/'results'
d = pd.read_csv(R/'daily.csv')
p = pd.read_csv(R/'paired.csv').query("period=='test'").set_index('mode')
plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False,
                     'font.size':13,'axes.spines.top':False,'axes.spines.bottom':False,
                     'axes.spines.right':False,'axes.spines.left':False})
ink,slate,blue,green,red,grid = '#122944','#50687B','#3765A7','#008174','#B83D41','#DEE7EF'
fig = plt.figure(figsize=(9,10.8),facecolor='#FAFCFE')
def words(x,y,msg,size=13,fg=ink,strong=False):
    fig.text(x,y,msg,color=fg,fontsize=size,weight='bold' if strong else 'normal',va='center')
words(.06,.955,'BTC 永续    /    V15 信号复核',22,ink,True)
words(.06,.915,'2026.11.16 – 12.15   ·   每笔名义 1,000 USDT   ·   已计入手续费、滑点与资金费',12,slate)
words(.06,.848,'01    同一套止盈止损，过滤后少赚了 103.93 USDT',17,ink,True)
words(.06,.809,'放量且主动量同向  31 笔',13,green,True)
words(.49,.809,'不过滤  169 笔',13,blue,True)
a = fig.add_axes([.135,.558,.704,.223],facecolor='none')
a.set_xlim(0,30)
a.set_ylim(-100,300)
a.yaxis.set_major_locator(ticker.MultipleLocator(100))
a.set_xticks([0,5,10,15,20,25,30],['期初','11/20','11/25','11/30','12/05','12/10','12/15'])
a.tick_params(colors=slate,length=0,pad=8,labelsize=12)
a.grid(axis='y',color=grid)
a.axhline(0,lw=1,color='#849AA9')
for col,color in [('base',blue),('candidate',green)]:
    y = np.r_[0,d[col].cumsum()]
    a.plot(y,color=color,lw=2.8)
    a.scatter([30],[y[-1]],color=color,s=48,clip_on=False,zorder=5)
    a.text(30.6,y[-1],f'{y[-1]:+.2f}',va='center',fontsize=14,weight='bold',color=color)
words(.06,.493,'按信号日累计净额。逐笔已平仓最大回撤从 112.06 降至 36.64 USDT。',12,slate)
words(.06,.423,'02    固定同样的 28 个入场点，只比较退出方式',17,ink,True)
words(.06,.386,'每个信号预留 4 小时，提前平仓也不再开新仓。下图净额单位为 USDT。',12,slate)
b = fig.add_axes([.28,.138,.64,.227],facecolor='none')
modes = ['bracket','trail','m30','m60','h4']
labels = ['止损 1R、止盈 2R','移动止损','30 分钟退出','60 分钟退出','4 小时退出']
b.set_xlim(-18,168)
b.set_ylim(4.5,-.5)
b.tick_params(axis='both',length=0,pad=8,labelsize=12,colors=ink)
b.set_xticks([])
b.set_yticks(range(5),labels)
b.axvline(0,color='#AFBFCD',lw=1,zorder=0)
for i,key in enumerate(modes):
    z = p.loc[key,'total']
    color = red if z<0 else green if i==0 else blue
    b.barh(i,z,color=color,height=.52)
    b.text(max(0,z)+3,i,f'{z:+.2f}',ha='left',va='center',color=color,weight='bold',fontsize=13)
words(.06,.091,'1R 为开仓时按小时波动确定的止损距离。两图入场次数不同，金额不能直接相减。',12,slate)
words(.06,.049,'仅为历史模拟。日均净额和相对增量的区间都跨过零，未通过升级条件。',12,red,True)
fig.savefig(sys.argv[1],dpi=150)
plt.close(fig)
