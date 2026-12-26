"""Compact static data tables for the Chinese research workbook. No wallet or network access."""
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RAW = HERE/'prints/results'
QUALITY = HERE/'quality/results'
ALT = HERE/'transfer/results'


def load():
    original = pd.read_csv(HERE/'quality/locked/decisions.csv').set_index('t')
    spot = pd.read_csv(HERE/'locked/decisions.csv').set_index('t')
    assert original.G.equals(spot.G)
    original[['X','X_keep']] = spot[['X','X_keep']]
    transferred = pd.read_csv(HERE/'transfer/locked/decisions.csv').set_index('t')
    qa = pd.read_csv(QUALITY/'summary.csv').query("side=='all' and reference=='any'")
    tr = pd.read_csv(ALT/'summary.csv').query("side=='all' and reference=='any'")
    cash = pd.read_csv(RAW/'summary.csv').query("side=='all'")
    return original, transferred, cash, qa, tr


def overview(cash,qa,tr):
    items = []
    for frame,names,labels,first in [
            (cash,['G','X','X_keep'],['原方向 G','现货价量 X','筛选后 X'],150),
            (qa,['G','A','B','G_on_B','A_on_B','B_on_B'],['原方向 G','永续量价 A','加入笔数 B',
                                         '同名单 G','同名单 A','同名单 B'],180),
            (tr[tr['sample']=='all'],['G','B','F','short_rest','long_conflict'],
             ['换时点 G','换时点 B','分歧保留空向 F','其余可核对空向','分歧保留多向'],180),
            (tr[tr['sample']=='far'],['F','short_rest'],['错开窗口 F','错开窗口其余空向'],180)]:
        for k,title in zip(names,labels,strict=True):
            x = frame[frame.model==k].set_index('lag')
            a,b = (x.loc[d] for d in [first,first+180])
            assert a.n==b.n
            sent = int(a.n-a.abstain)
            items.append([title,first,int(a.n),sent/24,int(a.right),a.rate,int(b.right),b.rate,int(a.dual),
                          int(a.early),a.net_bp,a.stress_bp])
    return pd.DataFrame(items,columns=['方法','起算秒','分母','月均发出','主档判对','主档准确率','慢档判对','慢档准确率',
                                      '两档都对','严格提前','主档净基点','压力成本净基点'])


def month_summary():
    rows = []
    qual = pd.read_csv(QUALITY/'monthly.csv').query("reference=='any'")
    alt = pd.read_csv(ALT/'monthly.csv.gz').query("reference=='any' and sample=='all'")
    for m in sorted(qual.month.unique()):
        cols = [m]
        for table,k in [(qual,'B_on_B'),(qual,'G_on_B'),(qual,'A_on_B'),(alt,'F'),(alt,'short_rest')]:
            z = table[(table.month==m)&(table.model==k)].set_index('lag')
            n = int(z.at[180,'n'])
            assert n==z.at[360,'n']
            cols.extend([n,int(z.at[180,'right']),int(z.at[360,'right'])])
        rows.append(cols)
    headers = ['月份']+[k+field for k in ['同名单 B','同名单 G','同名单 A','换时点 F','其余空向']
                    for field in [' 分母',' 对180',' 对360']]
    return pd.DataFrame(rows,columns=headers)


def ledger(f,root,first,models):
    h = pd.read_csv(root/('quotes.csv.gz' if root==ALT else 'quote.csv.gz'))
    def sign(k):
        return np.sign(f[k]).map({-1:'空',1:'多',0:'未判'})
    def binary(v):
        return np.where(v,'是','否')
    frame = pd.DataFrame(index=f.index)
    frame['基准时刻 UTC'] = pd.to_datetime(f.index,unit='ms',utc=True).strftime('%Y-%m-%d %H:%M')
    if root==ALT:
        frame['F 入选'] = binary(f.F==1)
        frame['其余可核对空向'] = binary(f.short_rest==1)
        past = pd.read_csv(ALT/'ledger.csv.gz').query("model=='G' and lag==180").set_index('t')
        assert f.index.equals(past.index)
        frame['事后间隔≥60分'] = binary(past.far==1)
    elif first==180:
        frame['B 入选'] = binary(f.B_keep==1)
        frame['核对后恢复'] = binary(f.before==0)
    else:
        frame['X 入选'] = binary(f.X_keep==1)
    for k in models:
        frame[k+' 方向'] = sign(k)
    for d in [first,first+180]:
        a = h[h.lag==d].set_index('t').loc[f.index]
        assert (a.valid==1).all()
        prefix = str(d)+'秒 '
        frame[prefix+'起价'] = a.entry/100
        frame[prefix+'终价'] = a.end/100
        frame[prefix+'实际'] = np.sign(a.end-a.entry).map({-1:'跌',0:'平',1:'涨'})
        movement = a.end/a.entry - 1
        for k in models:
            s = np.sign(f[k])
            frame[prefix+k+' 对错'] = np.where(s==0,'未判',np.where(s*movement>0,'对','错'))
        for k in ['G',models[-1]]:
            s = np.sign(f[k])
            frame[prefix+k+' 净基点'] = (s*(10000*movement-a.carry_bp)-7*(2+movement)).where(s!=0)
    if first==180:
        band = pd.read_csv(HERE/'delay/results/rows.csv.gz')
        label = 'quarter' if root==ALT else 'hour'
        for k in ['G','B']:
            scores = band[(band.clock==label)&(band.model==k)&(band.reference=='any')].set_index('t')
            assert scores.index.equals(f.index)
            frame[k+' 判对秒数'] = scores.correct_seconds
            frame[k+' 变化次数'] = scores.transitions
    return frame.reset_index(drop=True)


def recall_table():
    items = []
    for root,arm,labels in [(QUALITY,['G','B','B_on_B'],['整半点 G','整半点 B','整半点 B 筛选']),
                             (ALT,['G','B','F','short_rest'],['换时点 G','换时点 B','分歧保留空向 F','其余可核对空向'])]:
        s = pd.read_csv(root/'recall.csv')
        if 'sample' in s:
            s = s[s['sample']=='all']
        for name,label in zip(arm,labels,strict=True):
            for v in s[s.model==name].itertuples():
                items.append([label,v.lag,v.shift,{'long':'涨','short':'跌','all':'全部'}[v.market],
                              v.waves,v.aligned,v.opposite,v.miss,v.aligned/v.waves])
    return pd.DataFrame(items,columns=['方法','起算秒','触发偏移秒','波段方向','波段总数','同向','反向','漏报','同向覆盖率'])



def timing():
    r = HERE/'delay/results'
    rows = pd.read_csv(r/'summary.csv')
    trace = pd.read_csv(r/'trace.csv.gz')
    methods = [('hour','G_on_B','同名单 G'),('hour','A_on_B','同名单 A'),('hour','B_on_B','同名单 B'),
               ('hour','F','原分歧 F'),('quarter','F','换时点 F'),('quarter','short_rest','其余空向'),
               ('hour','G','原整半点 G'),('quarter','G','换时点 G')]
    overview,grid = [],pd.DataFrame({'延迟秒':range(180,361)})
    for clock,k,title in methods:
        z = rows[(rows.clock==clock)&(rows.model==k)]
        for item in z.itertuples():
            label = dict(long='看多',short='看空',all='全部')[item.side]
            if k in ['F','short_rest'] and label=='看空':
                continue
            ref = '首笔' if item.reference=='any' else '主动方向'
            overview.append([title,label,ref,item.n,item.endpoints,item.both_but_fail,item.all_lags,item.never,
                             item.mixed,item.average,item.net_bp,item.oracle480])
        ix = trace[(trace.clock==clock)&(trace.model==k)&(trace.reference=='any')].sort_values('lag')
        assert ix.lag.to_list()==grid['延迟秒'].tolist()
        grid[title+' 正确率'] = (ix.right/ix.n).values
        if k=='B_on_B':
            grid['B 同向'] = ix.aligned0.values
            grid['B 反向'] = ix.opposite0.values
            grid['B 漏报'] = ix.miss0.values
    return pd.DataFrame(overview,columns=['方法','方向','报价','分母','两端都对','两端对中间错','全程都对',
                                        '全程都错','会变化','等权准确率','平均净基点','事后留480最高准确率']),grid


def all_frames():
    old,transfer,cash,qa,tr = load()
    first = overview(cash,qa,tr)
    band,grid = timing()
    calendar = month_summary()
    receipt = ledger(old,RAW,180,['G','A','B'])
    shifted = ledger(transfer,ALT,180,['G','A','B'])
    cash_ref = ledger(old,RAW,150,['G','X'])
    days = pd.read_csv(HERE/'mismatch/daily/days.csv').query("kind=='trades'").copy()
    daily = days[['day','role','mismatches','ohlc','delta_count','delta_qty','delta_taker','max_close']].copy()
    daily['role'] = daily.role.map(dict(matched='对照日',outlier='异常日'))
    daily[['delta_qty','delta_taker']] = daily[['delta_qty','delta_taker']]/1000
    daily['max_close'] /= 100
    daily.columns = ['日期 UTC','类型','不符分钟','价位不符分钟','撮合数差','数量差 BTC','主动买量差 BTC','最大收价差 USDT']
    return [
        ('对照结果','同批时点比较方向','主档按表中秒数起算，慢档再等 180 秒。方向都看各自送达后 30 分钟。',first),
        ('逐月','每月有几条，判对几条','每组三列依次是分母、180 秒判对数、360 秒判对数。原时钟和新时钟分开统计。',calendar),
        ('整半点','原时钟的 665 条判断','首笔成交作参照，B 入选共 492 条。同一名单的 G 与 A 可直接对照。',receipt),
        ('换时点','每小时第 15 和 45 分钟的 631 条判断','F 入选时保留 G 空向，参看 G 净基点。事后间隔仅查时间重叠。',shifted),
        ('现货增量','加入现货前后的 665 条判断','行情方向来自 G 或 X。价格均取同一永续合约的原始逐笔。',cash_ref),
        ('延迟影响','两端都对，中间还会错吗？','延迟 180 至 360 秒，每秒一种情景。上限只用事后排序作数学检查，不可用于发报。',band),
        ('逐秒','181 个模拟送达时刻','各行用了相同的提醒。B 同向、反向与漏报对应原筛选名单。',grid),
        ('漏报','独立市场波段覆盖','提前 5 到 30 分钟的同向提醒才算覆盖。触发时刻偏移 59 秒用于检查分钟边界。',recall_table()),
        ('异常日','逐笔与分钟线的全日差异','差值均为逐笔重建减月包汇总。最大收价差按绝对值统计。',daily)]
