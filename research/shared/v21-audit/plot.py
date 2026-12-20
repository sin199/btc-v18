"""Visualize cumulative USDT with equal notional per trade. Requires Noto Sans CJK JP."""
import sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as md
import numpy as np
import pandas as pd

out = Path(sys.argv[1])
all_rows = pd.read_csv(out/'trades.csv')
x = all_rows.loc[(all_rows.period=='main') & (all_rows.venue=='bn')].sort_values('t')
net = x.net.to_numpy()/10  # 1,000 USDT notional
segment = x.groupby('episode').net.sum().nlargest(2)
excluded = x.episode.isin(segment.index)
without = np.where(excluded,0,net)
dates = pd.to_datetime(x.utc,utc=True) + pd.Timedelta(hours=8)
start, end = pd.Timestamp('2022-01-01',tz='UTC'),pd.Timestamp('2026-12-16',tz='UTC')
days = [start,*dates,end]
blue, red, ink, gray = '#1759CA','#C04436','#122741','#51657A'
plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False,
                     'font.size':11,'text.color':ink,'axes.edgecolor':'none',
                     'xtick.color':gray,'ytick.color':gray,'xtick.major.size':0,'ytick.major.size':0})
fig = plt.figure(figsize=(11,6.5),facecolor='white')
fig.text(.065,.923,'V21  |  剔除两段下跌行情，累计盈亏由正转负',size=20,weight='bold')
fig.text(.065,.865,'币安 BTCUSDT 永续    /    每笔固定名义 1,000 USDT    /    信号后 5 分钟入场，第 8 小时到期',size=11,color=gray)
ax = fig.add_axes([.09,.27,.76,.49])
ax.set_xlim(start,end)
ax.set_ylim(-160,220)
ax.set_yticks([-150,-100,-50,0,50,100,150,200])
ax.grid(axis='y',color='#E8EDF4')
ax.set_axisbelow(True)
ax.xaxis.set_major_locator(md.YearLocator())
ax.xaxis.set_major_formatter(md.DateFormatter('%Y'))
ax.tick_params(pad=8)
ax.axhline(0,color='#A9B8CD',lw=1.1)
for series, col, label in [(net,blue,'全部 124 笔'),(without,red,'剔除最佳两段后 106 笔')]:
    z = np.r_[0,series.cumsum(),series.sum()]
    ax.step(days,z,where='post',color=col,lw=2.2,label=label)
    ax.annotate(f'{series.sum():+.2f}',(end,series.sum()),xytext=(8,0),
                textcoords='offset points',va='center',color=col,size=14,weight='bold')
ax.legend(loc='upper left',frameon=False,ncols=2,handlelength=2.4,bbox_to_anchor=(-.01,1.19))
fig.text(.85,.815,'累计净额  /  USDT',ha='right',color=gray)
for i, episode in enumerate(segment.index):
    mask = (x.episode==episode).to_numpy()
    last = np.flatnonzero(mask)[-1]
    xx, yy = dates.iloc[last],net.cumsum()[last]
    ax.plot(xx,yy,marker='o',ms=7,color=blue,mec='white',mew=1.5)
    label = ['2022 年 5 月','2026 年 5–6 月'][i]+f'    +{net[mask].sum():.2f}'
    ax.annotate(label,(xx,yy),xytext=[(20,18),(-147,22)][i],textcoords='offset points',
                color=ink,arrowprops=dict(arrowstyle='-',color='#8A9AAE',lw=1))
fig.text(.066,.127,'两段合计 18 笔空单，贡献 %.2f USDT。红线将这 18 笔的盈亏记为零，其余信号和退出时点不变。'%net[excluded].sum(),size=11.8,weight='bold')
fig.text(.066,.066,'按 UTC 计至 2026 年 12 月 15 日，含手续费、滑点和资金费。事后剔除只检验盈亏集中程度，无法提前识别最佳行情。',color=gray,size=10)
fig.savefig(out/'dependence.png',dpi=135)
