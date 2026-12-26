"""One-screen overview of elapsed time and reclassification, on two separate denominators."""
from pathlib import Path
import sys
import pandas as pd
import matplotlib
matplotlib.use('Agg')
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from review.mobile import font

HERE=Path(__file__).resolve().parent
INK,TEAL,RED,BLUE,GRAY='#112D40','#006D67','#AD4127','#355C80','#4B6275'


def summary(dest):
    W,H=1200,1610
    fig=Figure(figsize=(W/120,H/120),dpi=120)
    def label(x,y,text,sz=30,color=INK,bold=False,align='left'):
        fig.text(x/W,1-y/H,text,fontproperties=font(bold),fontsize=sz*.60,
                 ha=align,va='center',color=color)
    def block(x,y,w,h,color):
        fig.add_artist(Rectangle((x/W,1-(y+h)/H),w/W,h/H,facecolor=color,
                                 transform=fig.transFigure,edgecolor='none',zorder=-1))
    def read(s):
        return pd.read_csv(HERE/'results'/s)
    a=read('transitions.csv').query('lag==120 and side=="all" and before=="original" and after=="both_later"').iloc[0]
    b=read('summary.csv').query('lag==150 and side=="all"').set_index('key')
    c=pd.read_csv(HERE/'symmetry/results/summary.csv').query('lag==150 and side=="all"').set_index('key')
    switches=pd.read_csv(HERE/'symmetry/results/changes.csv').query(
        'lag==150 and old=="G" and new=="F"').set_index('switch')
    assert a.n==737 and a.old==425 and a.new==421 and b.loc['D','right']==421
    assert all(c.loc[k,'n']==665 for k in ['G','C','F','F0'])
    assert switches.loc['all','n']==132 and switches.loc['short_to_long','n']==131
    assert [c.loc[k,'right'] for k in ['G','C','F','F0']]==[368,344,338,364]
    block(0,0,W,225,INK)
    label(60,52,'BTCUSDT    /    币安永续    /    历史模拟',29,'#9DDBCF',True)
    label(1140,52,'RG04   ·   方向与延迟',27,'#D0E1ED',False,'right')
    label(58,130,f'晚看半分钟，{a.gained+a.lost} 条提醒的对错变了',48,'white',True)
    label(60,190,'对比相同的 737 条提醒，收到后都观察 30 分钟。',29,'#DCE9F0')
    label(58,286,'01     送达时间变化',35,INK,True)
    label(1140,286,'2023.12 至 2026.11    ·    月均 20.47 条',26,GRAY,False,'right')
    for x,t,n,col in [(62,'延迟 2 分钟',a.old,BLUE),(610,'延迟 2 分 30 秒',a.new,TEAL)]:
        label(x,363,t,30,GRAY)
        label(x,435,f'{n/a.n:.2%}',66,col,True)
        label(x+284,447,f'{n} / {a.n} 条',28,GRAY)
    bar=1080*a.gained/(a.gained+a.lost)
    block(60,500,bar,20,TEAL)
    block(60+bar,500,1080-bar,20,RED)
    label(60,560,f'{a.gained} 条由错转对',31,TEAL,True)
    label(1140,560,f'{a.lost} 条由对转错',31,RED,True,'right')
    label(60,626,'晚半分钟后，看多 211 / 375，看空 210 / 362。提前且对 146 条。',29,GRAY)
    block(60,681,1080,2,'#CDDAE1')
    label(58,750,'02     新信息能否纠正方向',35,INK,True)
    label(1140,750,'2024.12 至 2026.11    ·    665 个时点',26,GRAY,False,'right')
    label(60,817,'每种方法都按延迟 150 秒的首笔聚合成交价计算。',30,GRAY)
    x0,width=420,449
    limit=x0+.70*width
    for j,(k,title,col) in enumerate([('G','原模型',TEAL),('C','原信号与 90 秒价格',BLUE),
                                      ('F','再加主动买卖量',RED),('F0','去掉固定偏向（事后）',BLUE)]):
        y=900+j*82
        r=c.loc[k]
        label(60,y,title,30,INK,k=='G')
        block(x0,y-12,width,24,'#ECF1F4')
        block(x0,y-12,width*r.rate,24,col)
        label(1140,y,f'{int(r.right)} 条    {r.rate:.2%}',31,col,True,'right')
    block(limit-1,865,2,317,'#657C8B')
    label(limit,1206,'70% 目标',24,GRAY,False,'center')
    block(58,1254,1084,224,'#EEF5F6')
    label(82,1303,'新模型改判 132 次，131 次从空转多',37,INK,True)
    label(82,1362,'这 131 次中，51 次改对、80 次改错。去偏后仍比原模型少对 4 条。',29,GRAY)
    label(82,1422,'两组样本有重叠。合约成交记录只作价格参照，无法保证实际成交。',27,GRAY)
    label(60,1543,'sin199 / btc-v18    ·    历史区间已反复研究    ·    未接账户或下单',26,GRAY)
    fig.savefig(dest,dpi=120,metadata={'Software':'BTC Research'})


if __name__=='__main__':
    summary(Path(sys.argv[1]))
