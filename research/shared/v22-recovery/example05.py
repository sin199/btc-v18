"""Create a single historical illustration, separate from the 90-day results."""
import csv
from datetime import datetime
import gzip
import json
from pathlib import Path
import sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
PREV = HERE.parent/'v22-persistence'
sys.path.insert(0,str(PREV))
from journal import data,read,OLD,M,ZONE

T0 = 1797638100000
def time(ts):
    return datetime.fromtimestamp(ts/1000,ZONE).strftime('%H:%M')


def case(last):
    folders = sorted(d for d in (PREV/'settled/snapshots').iterdir() if d.name<=last)
    _,markets,stop = data([OLD/'inputs',*folders])
    m = markets['bn']
    rows = read(PREV/f'settled/journal/{last}.csv')
    r, = [v for v in rows if int(v['t'])==T0 and v['venue']=='bn']
    assert r['side']=='1' and r['passed']=='True' and r['beijing']=='2026-12-19 07:55'
    for tick in ['0901']:
        file = PREV/f'settled/due/bn{tick}.json.gz'
        if file.is_file():
            with gzip.open(file) as f:
                raw, = json.load(f)
            values = list(map(float,raw[1:5]))
            if raw[0] in m:
                assert m[raw[0]]==values
            if raw[0]==stop:
                m[stop] = values
                stop += M
    limit = min(66,(stop-T0)//M)
    scores = []
    for minute in range(1,limit+1):
        t = T0+minute*M
        v = dict(beijing=time(t),close=m[t-M][3])
        for col,w,name in [('d',1,'V15'),('fresh',6,'V17')]:
            if minute<w:
                continue
            entry = m[T0+w*M][0]
            assert entry==float(r[col+'_entry'])
            v[name+'_entry'] = entry
            h = minute-w
            if h in (30,45,60):
                outcome = int(v['close']>entry)
                v[name+'_outcome'] = ('对' if outcome else '未对')
                v[name+'_minutes'] = h
                if r[col+str(h)]:
                    assert outcome==int(r[col+str(h)]) and v['close']==float(r[col+str(h)+'_close'])
                else:
                    interim = read(PREV/f'settled/due/bn{time(t).replace(":","")}.csv')
                    hit, = [line for line in interim if line['clock']==col and int(line['minutes'])==h]
                    assert int(hit['right'])==outcome and float(hit['close'])==v['close']
        scores.append(v)
    return scores


def render(rows,dest):
    plt.rcParams.update({'font.family':'Noto Sans CJK JP','axes.unicode_minus':False})
    fig = plt.figure(figsize=(12,6.8),dpi=135,facecolor='#FAFBFC')
    dark,ink,muted = '#122E46','#244964','#49667B'
    colors = ['#006E68','#8E5014']
    fig.text(.067,.927,'BTC 永续合约    /    V22 第五轮     ·     币安历史回放',color=colors[0],size=12)
    fig.text(.067,.852,'同一个做多方向，晚五分钟起算会怎样？',size=22,color=dark,weight='bold')
    fig.text(.067,.797,'北京时间 2026 年 12 月 19 日     ·     两次判断均等一分钟，以各自开盘价为基准',size=11,color=muted)
    ax = fig.add_axes([.095,.345,.85,.38])
    ax.set_facecolor('#FAFBFC')
    prices = [r['close'] for r in rows]
    x = range(1,len(rows)+1)
    ax.plot(x,prices,color=ink,lw=2.1)
    ax.set_xlim(.5,68)
    ax.set_ylim(min(prices)-105,max(prices)+105)
    ax.text(-.075,1.04,'USDT',transform=ax.transAxes,color=muted,size=9)
    tick = [1,11,21,31,41,51,61,66]
    ax.set_xticks(tick,[time(T0+j*M) for j in tick])
    ax.tick_params(axis='both',colors=muted,labelsize=9,length=0,pad=7)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis='y',color='#DFE7EB',lw=.9)
    for j,(name,display,w) in enumerate([('V15','V15',1),('V17','V17.1',6)]):
        color = colors[j]
        entry = rows[w-1][name+'_entry']
        ax.hlines(entry,w,66,color=color,linestyle=(0,(4,4)),lw=1,alpha=.8)
        ax.plot(w,entry,'o' if not j else 's',color=color,ms=6)
        yy = .192-j*.064
        fig.text(.067,yy,display+'     '+time(T0+(w-1)*M)+' 多',size=12,weight='bold',color=color)
        fig.text(.229,yy,f'起点  {entry:,.1f}',color=ink,size=11)
        for col,h in enumerate([30,45,60]):
            idx = w+h
            tag = '待到期'
            if idx<=len(rows):
                val = prices[idx-1]
                ax.plot(idx,val,'o' if not j else 's',ms=7,color=color,mec='white',mew=1)
                ax.annotate(f'{h}分',(idx,val),textcoords='offset points',
                    xytext=(0,10 if (idx==36 or idx==46 or idx==61 or idx==66) else -18),
                    color=color,ha='center',size=9)
                tag = f"{rows[idx-1][name+'_outcome']}   {val:,.1f}"
            fig.text(.408+col*.188,yy,f'{h}分   {tag}',size=10.8,color=color)
    fig.add_artist(plt.Line2D([.067,.946],[.253,.253],transform=fig.transFigure,color='#C9D7DF',lw=.9))
    fig.text(.067,.046,'曲线表示一分钟收盘价，圆点和方块为判分时点。方向结果不含费用。单次回放不用于估算未来正确率。',
             color=muted,size=10)
    fig.savefig(dest/'case.png',dpi=135)
    plt.close(fig)


def build(dest,last='20261219T0100Z'):
    dest.mkdir(parents=True)
    rows = case(last)
    if last=='20261219T0100Z':
        assert len(rows)==66
    with (dest/'case.csv').open('w') as fp:
        fields = ['beijing','close','V15_entry','V17_entry','V15_minutes','V15_outcome','V17_minutes','V17_outcome']
        w = csv.DictWriter(fp,fieldnames=fields,lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
    render(rows,dest)
    print(len(rows),rows[-1])


if __name__=='__main__':
    build(Path(sys.argv[1]),*sys.argv[2:])
