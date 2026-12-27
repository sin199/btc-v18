"""Produce a static, formula-free, offline workbook for the simulation."""
from datetime import datetime,timezone
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from near.review.workbook import Book, GREEN, NAVY, ORANGE, WHITE, TEXT
from ..files import HERE, check, require_files

W={'primary':'主窗','early':'早期','recent':'最近'}
DIR={'long':'多','short':'空','all':'合计'}
MAIN=['P','F','R','H','K_R','K_P']
MODELS=MAIN+['U_R','U_P','C_at_P','P_at_R','V','M','L']
LABEL=dict(P='P   原量价',F='F   只改方向',R='R   重新选时',H='H   旧筛选',
           K_R='K_R   溢价补发',K_P='K_P   量价补发',U_R='U_R   只冷却补R',U_P='U_P   只冷却补P',
           C_at_P='C   同样本重判',P_at_R='P   在 R 时间',V='V   异向放弃',M='M   同样本重选',L='L   溢价慢 5 分')
STATES=dict(same='先同向',opposite='先反向',none='未碰线',tie='同秒双碰',unknown='未知')
BASES=dict(up='固定多',down='固定空',trend15='15 分顺向',fade15='15 分逆向',
           trend1='首分顺向',fade1='首分逆向',press='溢价顺向',contra='溢价逆向')


def read(file):
    return pd.read_csv(HERE/file,float_precision='round_trip')


def join(file):
    return pd.concat([read(path+'results/'+file) for path in ('','pace/')],ignore_index=True)


def divide(a,b):
    return a/b if b else None


def price(x):
    return x/100 if x else None


def time(t,offset=0):
    return datetime.fromtimestamp(t/1000+offset*3600,timezone.utc).replace(tzinfo=None) if t else None


def cell(v):
    if pd.isna(v):
        return None
    return v.item() if isinstance(v,np.generic) else v


class Report(Book):
    def __init__(self,file):
        super().__init__(file)
        self.w.set_properties(dict(title='BTC 永续｜重判、换时与补发',author='BTC Research',
                                   created=datetime(2026,12,27)))
        self.warnbar=self.style(10,True,ORANGE,'#FFF2E1','left',indent=1)
        self.foot=self.style(10,False,TEXT,'#EEF4F8','left',indent=1)

    def add(self,name,title,desc,widths,freeze=1,span=None):
        sh=self.w.add_worksheet(name)
        sh.hide_gridlines(2)
        sh.set_tab_color(GREEN if name in ['读数','先往哪边','逐条方向','逐月'] else NAVY)
        sh.set_landscape()
        sh.fit_to_pages(1,0)
        sh.set_zoom(85 if len(widths)>12 else 95)
        sh.repeat_rows(0,3)
        sh.set_footer('&L BTCUSDT   公开市场历史模拟    RG14&R&P / &N')
        for i,w in enumerate(widths):
            sh.set_column(i,i,w)
        n=span or len(widths)
        for i,(v,style,height) in enumerate([(title,self.title,37),(desc,self.note,28)]):
            sh.merge_range(i,0,i,n-1,v,style)
            sh.set_row(i,height)
        sh.set_row(2,7)
        sh.freeze_panes(4,freeze)
        return sh

    def grid(self,name,title,desc,widths,header,kinds,rows,freeze=1,span=None):
        sh=self.add(name,title,desc,widths,freeze,span)
        self.table(sh,3,header.split(),[[cell(z) for z in row] for row in rows],kinds.split())
        return sh

    def band(self,s,row,value,color):
        s.merge_range(row,0,row,9,value,color)
        s.set_row(row,26)


def overview(b,s,m):
    t=b.add('读数','BTCUSDT 永续    /    改方向、换时间、少时补发',
            '主窗  2023.12 — 2026.05   ·   以 T 为起点，模拟第 3 或第 6 分钟收到，再看 30 分钟方向。只做历史研究。',
            [21,10,11,13,11,13,11,12,12,15])
    month=m.query("window=='primary' and lag==180").groupby('model').n
    rows=[]
    a=s.query("window=='primary' and side=='all'").set_index(['model','lag'])
    for name in MAIN:
        f,q=a.loc[(name,180),:],a.loc[(name,360),:]
        k=month.get_group(name)
        check(len(k)==30 and k.sum()==f.n==q.n,'month coverage')
        rows.append([LABEL[name],f.n,f.right,f.rate,q.right,q.rate,f.n/30,int((k<20).sum()),f.both,f.net_bp])
    b.table(t,3,['模拟方法','条数','3 分对','3 分准确率','6 分对','6 分准确率','月均条数','不足 20\n的月数','两档均对','3 分净值\n基点 / 条'],
            rows,['key','num','num','percent','num','percent','decimal','num','num','bp'],False)
    b.band(t,11,'01    同一时间重判，能多判对几条？',b.strip)
    changes=read('changes/changes.csv').query("window=='primary' and old=='P' and lag==180")
    g=changes.query("new=='F' and action=='flip'")
    b.band(t,12,f"F 只改了 {g.cases.sum()} 条，改对 {g.new_hit.sum()} 条、改错 {g.old_hit.sum()} 条。其余时间和方向保持不变。",b.foot)
    v=changes.query("new=='R' and action=='in'")
    u=changes.query("new=='R' and action=='out'")
    b.band(t,13,f"R 新增 {v.cases.sum()} 条，对 {v.new_hit.sum()} 条。被替换的 {u.cases.sum()} 条里原来有 {u.old_hit.sum()} 条正确。",b.foot)
    b.band(t,15,'02    补发增加覆盖，能否解决准确率的缺口？',b.strip)
    bound=read('pace/floor/results/minimum.csv').set_index('model').loc['K_R']
    b.band(t,16,f"保留 {int(bound.retained)} 条 H，补入 {int(bound.extras)} 条 R。即使补发全对，至少也需 {int(bound.would_need_perfect)} 条补发才可能让两档总体到 70%。",b.foot)
    b.band(t,17,'主目标要求两档的总体和多空各 ≥ 70%，30 个月至少 600 条，每侧至少 100 条。历史重用，未通过不能升级。',b.warnbar)
    b.band(t,19,'03    使用本表',b.strip)
    for j,r in enumerate([
        '“先往哪边”单列收到后先走对、先走反和没触线。看全部提醒时不剔除走得慢的市场。',
        '“逐条方向”按相同锚点追溯。多个方案会重复引用同一条行情，请先按方法筛选，不要将不同方案相加。',
        '“启动漏报”分开统计没提醒与方向相反。“月包核对”是独立诊断，未回填原定日包成绩。',
        '每端按 7 或 15 基点并计资金费。净值为固定观察长度下的方向变动参考，非实际成交或账户盈利。'
    ]):
        b.band(t,20+j,r,b.foot)
    t.print_area(0,0,23,9)
    t.fit_to_pages(1,1)


def totals(b,s):
    a=s[s.model.isin(MODELS)].copy()
    rows=[[W[r.window],LABEL[r.model],r.lag/60,DIR[r.side],r.n,r.right,r.rate,r.missing,r.flat,r.early,
           r.priced,r.gross_bp,r.funding_bp,r.net_bp,r.stress_bp,r.aggressive_right,r.aggressive_net_bp]
           for r in a.itertuples()]
    b.grid('方向与成本','方向、不同延迟与模拟成本',
           '净值只对价格及资金费完整的提醒求均值。3.5、6.5 分钟为延迟扰动。主动侧用多买空卖、终点反向的首笔成交。',
           [10,22,11,10,11,11,12,11,9,12,11,12,12,12,12,13,14],
           '窗口 方法 收到分 方向 提醒 对 正确率 缺价 平价 严格提前 有净值 毛基点 资金费基点 净7基点 净15基点 主动侧对 主动净7基点',
           'key left decimal left num num percent num num num num bp bp bp bp num bp',rows,2,12)


def monthly(b,m):
    a=m[m.model.isin(MAIN)&m.lag.isin([180,360])].sort_values(['month','lag','model'])
    rows=[[r.month,W[r.window],LABEL[r.model],int(r.lag/60),r.n,r.right,divide(r.right,r.n),r.long,r.long_right,
           divide(r.long_right,r.long),r.short,r.short_right,divide(r.short_right,r.short),r.early,r.priced,
           divide(r.net_sum_bp,r.priced)] for r in a.itertuples()]
    sh=b.grid('逐月','每月有多少提醒，方向对了多少',
              '按 T 所在的 UTC 自然月。保留零提醒和样本少的月份。空白比例表示分母为零，先选方法和延迟再统计。',
              [13,10,22,11,9,9,12,9,9,12,9,9,12,11,11,12],
              '月份 窗口 方法 收到分 提醒 对 正确率 多 多对 多正确率 空 空对 空正确率 严格提前 有净值 净7基点',
              'key left left num num num percent num num percent num num percent num num bp',rows,3,12)
    sh.conditional_format(4,4,3+len(rows),4,{'type':'cell','criteria':'<','value':20,'format':b.warn})


def first(b):
    a=read('first/results/summary.csv')
    a=a[a.model.isin(MAIN)&a.control.eq('original')]
    rows=[[W[r.window],LABEL[r.model],int(r.lag/60),DIR[r.side],r.n,r.same,r.opposite,r.none,r.tie,r.unknown,
           r.of_all,r.of_resolved,r.waiting_ok,r.strict,r.lost_direction,r.recovered]
          for r in a.itertuples()]
    b.grid('先往哪边','收到后先上涨还是先下跌',
           '按收到首价上下 0.20% 看先后。“可判中对”只选先后明确的样本。“后转错”和“后转对”要求终点严格反向。',
           [11,22,11,9,10,11,11,11,12,10,13,13,12,12,12,12],
           '窗口 方法 收到分 方向 全部 先同向 先反向 未碰线 同秒双碰 未知 全部中对 可判中对 有提前量 严格提前 后转错 后转对',
           'key left num left num num num num num num percent percent num num num num',rows,2,12)


def recall(b):
    a=join('recall.csv')
    a=a[a.model.isin(MAIN)&a.lag.isin([180,360])]
    rows=[[W[r.window],LABEL[r.model],int(r.lag/60),DIR[r.side],r.edge_s,r.waves,r.same,r.opposite,r.miss,r.recall]
          for r in a.itertuples()]
    b.grid('启动漏报','独立波段中的同向、反向与静默',
           '从触发时刻向前看 5 至 30 分钟。0 秒与 59 秒分别把首次触线记在该分钟的开头和末秒。',
           [11,22,11,12,13,13,11,11,13,13],
           '窗口 方法 收到分 波段方向 触发秒 波段数 同向 反向 无提醒 同向占比',
           'key left num left num num num num num percent',rows,2)


def describe(r):
    if r.entry<=0 or r.end<=0:
        return '缺价'
    if r.end==r.entry:
        return '平价'
    return '对' if r.endpoint_ok else '错'


def detail(b):
    s=read('first/results/states.csv.gz')
    s=s[s.model.isin(MAIN)]
    data=join('ledger.csv.gz')
    cols=['t','model','lag']
    data=data[cols+['origin','net_bp']]
    f=s.merge(data,on=cols,validate='1:1').sort_values(['t','model','lag'])
    pairs=f.groupby(['t','model'],sort=False)
    check(pairs.size().eq(2).all(),'both delays')
    fast=f[f.lag==180]
    slow=f[f.lag==360]
    rows=[]
    for r,z in zip(fast.itertuples(),slow.itertuples(),strict=True):
        check((r.t,r.model,r.direction)==(z.t,z.model,z.direction),'paired roster')
        code={'local':'新时钟','H':'旧筛选','extra':'补发'}[r.origin]
        row=[time(r.t),time(r.t,8),r.model,DIR['long' if r.direction>0 else 'short'],W[r.window],code]
        for a in [r,z]:
            row.extend([price(a.entry),price(a.end),describe(a),STATES[a.state],
                        int(a.hit_sec) if a.hit_sec>=0 else None,a.net_bp,'是' if a.strict else '否'])
        rows.append(row)
    fields='首价 终价 判断 首触 秒数 净基点 提前'.split()
    header='锚点T_UTC 锚点T_北京 方法 方向 窗口 来源 '+' '.join(f'{j}分{v}' for j in [3,6] for v in fields)
    b.grid('逐条方向','逐条核对两次延迟下的方向',
           '时间为锚点 T。各列按 T 加 3、6 分钟起算。价格 USDT，“秒数”从名义收到到首次触及。净基点使用每端 7 基点。',
           [23,23,11,9,10,11]+[15,15,12,13,11,13,11]*2,header,
           'time time key left left left'+' price price text text num bp text'*2,rows,3,12)


def replaced(b):
    a=read('pace/results/replaced.csv.gz')
    a=a[a.rule.isin(['K_R','K_P'])].sort_values(['t','rule','lag'])
    rows=[[W[r.window],r.rule,time(r.t),'新增' if r.action=='insert' else '挤出',time(r.by_t),
           '多' if r.direction>0 else '空',int(r.lag/60),'对' if r.right else '未对',
           '是' if r.early else '否',r.net_bp] for r in a.itertuples()]
    b.grid('补发与挤出','补发带来了什么，又挤掉了什么',
           '一小时内只保留先来的提醒。阻挡时间只在已有 H 被挤出时填写。以下只列变化，原 H 中未变的提醒另见逐条方向。',
           [10,13,23,10,23,9,11,11,12,13],
           '窗口 方法 锚点T_UTC 去向 阻挡时间_UTC 方向 收到分 判断 严格提前 净7基点',
           'key left time left time left num text text bp',rows,2)


def baseline(b,s):
    rows=[]
    for clock,method in [('P','F'),('R','R')]:
        a=s.query("window=='primary' and side=='all'").set_index(['model','lag'])
        for lag in [180,360]:
            trial=a.loc[(method,lag),:]
            for code,label in BASES.items():
                ref=a.loc[(clock+'_'+code,lag),:]
                check(ref.n==trial.n,'same time')
                rows.append([method,int(lag/60),label,ref.n,trial.right,ref.right,trial.rate,ref.rate,
                             trial.rate-ref.rate,ref.abstain,trial.net_bp,ref.net_bp])
    b.grid('同刻比较','用相同时间的简单方向作对照',
           '主窗。按每个方法的同一张时间表比较，分母完全相同。零方向保留在分母，不能算对。差值为研究方法减简单对照。',
           [11,11,16,11,11,11,13,13,13,12,14,14],
           '方法 收到分 对照 提醒 方法对 对照对 方法率 对照率 正确率差 对照不判 方法净基点 对照净基点',
           'key num left num num num percent percent percent num bp bp',rows,2)


def limits(b):
    f=read('pace/floor/results/minimum.csv')
    rows=[]
    for r in f.itertuples():
        rows.append([r.model,r.n,r.retained,r.old_fast,r.old_slow,r.extras,r.would_need_perfect,
                     r.needed_at_n,r.weaker_ceiling,r.weaker_rate,r.total_min_changes,r.side_min_changes])
    b.grid('目标缺口','固定提醒时间后，至少要改多少原判断',
           '纯事后上限，仅为数学边界。允许看未来任改补发方向。P、F、R、H 无补发。“改旧”只数原有方向须翻转的条数。',
           [12,10,12,13,13,10,15,13,14,14,14,16],
           '方法 提醒 留存旧 旧3分对 旧6分对 增补 需完美新增 需正确数 较弱档上限 上限占比 总体需改旧 分多空需改旧',
           'key num num num num num num num num percent num num',rows)


def gaps(b):
    f=read('gaps/results/bounds.csv')
    f=f[f.side.eq('all')&f.model.isin(MAIN)&f.lag.isin([180,360])]
    rows=[[W[r.window],r.model,'全体' if r.scope=='full' else '仅补发',int(r.lag/60),r.n,r.suspect,r.at_feature,
           r.daily_missing,r.month_missing,r.right,r.month_right,r.terminal_changed,r.first_changed,
           r.worst_fraction,r.best_fraction] for r in f.itertuples()]
    b.grid('月包核对','原始成交日包和按 UTC 分日的月包',
           '存在差异的 37 分钟窗全部算错或全算对，得到两个边界。补发表仅检查补入部分。独立复核不回填原计分。',
           [11,12,12,10,10,12,12,12,12,11,11,12,12,12,12],
           '窗口 方法 范围 收到分 提醒 争议窗 首分争议 日包缺价 月包缺价 日包对 月包对 终点评分变 首触方向变 全错下界 全对上界',
           'key left left num num num num num num num num num num percent percent',rows,2,12)


def notes(b):
    sh=b.add('定义','读表说明   /   BTCUSDT 永续历史模拟',
             '数据来自币安 Binance Vision，原始档案、程序及逐份摘要可在 GitHub 研究分支核对。', [21,98])
    sh.write_row(3,0,['项目','口径与限制'],b.col)
    sh.set_row(3,30)
    items=[
        ('时间范围','主窗 2023.12 至 2026.05。早期 2021.12 至 2023.11。最近 2026.06 至 11。三个窗口分开，后两段均为历史迁移检查。'),
        ('收到时间','每小时 07、22、37、52 分是新锚点 T。先看完第一分钟，最早 T+60 秒可知。表中的 3 分钟指 T+180 秒，距离最早可知约两分钟。实际通知速度未测。'),
        ('训练隔离','P、F、R 等每半年向前取四个日历月，最后一个标签与测试至少隔开 24 小时。多空分别拟合。H 为先前筛选器的历史名单，单独对照。'),
        ('方向是否正确','取指定时间起十秒内首笔公开成交价，比较 30 分钟后同口径价格。严格同向才计对。平价、缺价和弃判保留在分母。'),
        ('费用','简单方向变动减资金费，再扣每端 7 或 15 基点。按各端名义折算。1 基点为 0.01%。未核实的费用不补零。固定观察终点不代表退出建议。'),
        ('先触与提前','先触按收到价上下 20 基点，最先触及那一秒决定。收到之前没碰参考线且收到后至少 5 分钟才先走对，算有提前量。终点也同向才算严格提前。'),
        ('漏报','独立按每五分钟找半小时位移至少 20 基点、首次触及在第 5 至 29 分钟且末端同向的波段。按触及去重 1 小时，分开统计同向、反向和未收到。'),
        ('P、F、R','P 用量价，F 在 P 的时点用含溢价的模型改方向，R 用含溢价的模型重新选时。V 只在意见不合时放弃。L 把溢价信息额外推迟 5 分钟。'),
        ('C、M、P_at_R','C 与溢价模型采用相同训练行但只看量价。C_at_P 在 P 时间重判，M 由 C 重新选时。P_at_R 在 R 的时间使用原 P 方向。'),
        ('H 与补发','H 用已发表旧筛选。K_R、K_P 仅在观察满 30 天且此前 30 天合计少于 20 条时尝试补发。U_R、U_P 取消这两个限制，仍共用一小时冷却。'),
        ('目标缺口','保留旧方向不变时，即使每条新增均在两档正确，仍需“需完美新增”的数量才可能达标。改旧计数允许用未来结果翻转方向，只是必要条件。'),
        ('局限','有编号跳跃、档案间差异及已多次研究的历史。价格可见不等于可成交。未连接账户，没有订单、部署或实际通知。')
    ]
    for j,(name,desc) in enumerate(items,4):
        sh.set_row(j,50)
        sh.write(j,0,name,b.cell('key',j%2))
        sh.write(j,1,desc,b.style(10,False,TEXT,WHITE if j%2==0 else '#F0F5F9','left',wrap=True,indent=1))


def run(out):
    require_files('RESULTS','PACE_RESULTS','FIRST_RESULTS','CHANGES','FLOOR_RESULTS','GAPS')
    check(not out.exists(),'existing file')
    s=join('summary.csv')
    m=join('months.csv.gz')
    b=Report(out)
    overview(b,s,m)
    totals(b,s)
    monthly(b,m)
    first(b)
    recall(b)
    detail(b)
    replaced(b)
    baseline(b,s)
    limits(b)
    gaps(b)
    notes(b)
    b.w.close()


if __name__=='__main__':
    run(Path(sys.argv[1]))
