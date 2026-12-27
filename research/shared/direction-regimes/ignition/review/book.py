"""A filterable static workbook covering sends and omissions. Never fetches external data."""
from datetime import datetime,timedelta
from pathlib import Path
import sys
import xlsxwriter
import pandas as pd

from first_move.review.book import Pages,STAMP,FRACTION,BASIS,PRICE,TEAL,NAVY,RUST,LIGHT
from premium.files import check
from ..gate import ROOT,verify

MODEL={'W':'W 启动','A':'A 波动','V':'V 振幅','U':'U 合并','H':'H 旧主组','B':'B 隔条'}
PHASE={'primary':'主窗','recent':'近期'}
DECISION={'send':'发出','reject':'筛掉','cooldown':'冷却'}
SIDE={'long':'多','short':'空','all':'全部'}
RESTART={'full':'完整恢复','every_row':'每条恢复','empty':'清空排名','sent_only':'只恢复发出'}
TARGET={'activity':'两档触线','launch':'提前机会','early_both':'提前且对','end3':'3分终点对',
        'end6':'6分终点对','if_launch':'机会内判对'}


def data(file):
    return pd.read_csv(ROOT/file)


def decision_time(t):
    return datetime(1970,1,1)+timedelta(milliseconds=int(t))


def cover(p):
    s=p.tab('研究结论')
    s.set_column(0,0,17)
    s.set_column(1,6,15)
    s.freeze_panes(4,1)
    s.set_portrait()
    s.fit_to_pages(1,1)
    def note(i,txt,style=None):
        s.merge_range(i,0,i,6,txt,style or p.explain)
        s.set_row(i,25)
    note(0,'RG16    /    BTCUSDT 永续    •    提前预警时点研究',p.title)
    s.set_row(0,39)
    note(1,'历史模拟    2023.12 至 2026.05    主窗 30 个完整月    方向按模拟收到后 30 分钟涨跌判断')
    note(2,'新筛选 W 月均 22.7 条，方向未达到 70%。保留 H 作为对照，不替换正式系统。',p.warn)
    s.set_row(3,28)
    s.write_row(3,0,['方法','提醒数','3分方向','6分方向','两档触线','提前机会','提前且对'],p.band)
    x=data('results/summary.csv').query("window=='primary' and side=='all'").set_index(['method','lag'])
    for i,k in enumerate(['W','H','U','A','V','B'],4):
        a,b=x.loc[(k,180)],x.loc[(k,360)]
        cols=[MODEL[k],a.n,a.right_rate,b.right_rate,a.activity_rate,a.launch_rate,a.early_both_rate]
        for j,v in enumerate(cols):
            style=p.fmt(num_format=FRACTION if j>=2 else 'General',bold=i in [4,5],
                        font_color=RUST if i==4 else TEAL if i==5 else NAVY,
                        bg_color=LIGHT if i%2==0 else '#FFFFFF')
            s.write(i,j,v,style)
        s.set_row(i,25)
    note(11,'分母是该方法的全部提醒。W 的 163 次提前机会中，84 次判对，79 次判反。',p.good)
    note(12,'H、P 为两组历史候选。O 是各自原方向。筛选按已知量价决定是否提醒，方向始终不变。')
    note(13,'W 学习严格提前机会，A 学习是否触线，V 看过去一小时振幅，U 不筛，B 热身后隔条。')
    note(14,'两档均按 T 后 3、6 分钟模拟收到，当时首笔价与半小时后首笔价作比较。T 为时间锚。')
    note(15,'触线指 30 分钟内先走出上方或下方 0.20%。两档触线允许两次的首触方向不同。')
    note(16,'提前机会要求此前未触线，两档收到至少 5 分钟后才首触，两档首触与终点都同向。')
    note(17,'提前且对还要求原方向正确。是否有机会只在事后确认，不能提前按结果筛选。')
    note(18,'主窗和近期（2026.06 至 11）分列。按 UTC 归月，北京时间为 UTC+8。价格单位 USDT。')
    note(19,'净基点按两端各 7 基点并计资金费，压力按各 15 基点。波段覆盖和提醒命中使用不同分母。')
    note(20,'候选页含拒绝和冷却。重启为每月模拟状态丢失，保留上次发出时刻。恢复完整历史可复现。')
    note(21,'排序页在同一月、同一来源和同一方向内配对。AUC 衡量排序，0.5 为随机水平。')
    note(22,'候选重用公开历史，不代表前瞻、真实通知或实际成交。资料来源为 Binance Vision。')
    note(24,'读表    候选与取价  /  筛选和重启  /  分组  /  月度  /  漏报  /  逐秒  /  排序',p.band)


def details(p):
    votes=data('locked/states.csv.gz').sort_values('t')
    ev=data('results/events.csv.gz').set_index(['t','lag']).sort_index()
    states=data('recovery/results/states.csv.gz').pivot(index='t',columns='mode',values='reason')
    summary=[]
    details=[]
    for v in votes.itertuples():
        a=ev.loc[(v.t,180)]
        b=ev.loc[(v.t,360)]
        utc=decision_time(v.t)
        result='提前对' if a.early_both else '提前反' if a.launch else '无机会'
        yes=lambda x:'是' if x else '否'
        end=lambda x:'对' if x.right else '平' if x.flat else '错'
        head=[utc,v.panel,PHASE[v.window],'多' if v.O>0 else '空',DECISION[v.W_state]]
        details.append(head+[end(a),end(b),yes(a.activity),result,a.entry/100,a.end/100,b.entry/100,b.end/100,
                     a.net_bp,b.net_bp,'待核' if a.flag else '正常',utc+timedelta(hours=8)])
        summary.append(head+[v.hist,v.W_below,v.W_below/v.hist if v.hist else None,
                       *[DECISION[getattr(v,k+'_state')] for k in 'AVUBH'],
                       *[DECISION[states.at[v.t,k]] for k in ('full','sent_only','empty')]])
    p.table('候选与取价','全部候选与模拟起终价格   /   时间先后排列',
            '筛选 W 状态为“发出”即可查看主方案。待核代表已知行情档案疑点。受拒绝和冷却影响的记录也保留事后取价。',
            '时间锚UTC 源 时段 原方向 W状态 3分方向 6分方向 两档触线 机会结果 3分首价 3分终价 6分首价 6分终价 3分净基点 6分净基点 档案 时间锚北京',
            details,{0:23,9:15,10:15,11:15,12:15,16:23},{0:STAMP,16:STAMP,9:PRICE,10:PRICE,11:PRICE,12:PRICE,
            13:BASIS,14:BASIS},1)
    p.table('筛选决定','只用当时已知数据   /   原判断与三种恢复结果',
            '排名为历史中分数不高于当前的比例，前 20 条直接过筛。历史不足时不能把排名当作概率。',
            '时间锚UTC 源 时段 原方向 W状态 历史数 不高于当前 W排名 A状态 V状态 U状态 B状态 H状态 完整恢复 只恢复发出 清空排名',
            summary,{0:23,6:17,13:16,14:18,15:16},{0:STAMP,7:FRACTION},1)


def exports(p):
    summary=data('results/summary.csv')
    p.table('分组','模拟收到后的方向和成本    /    分方法和多空',
        '所有命中率均按该行的全部提醒计算。净基点、压力基点为每条均值。待核数来自已有档案核对。',
        '时段 方法 延时秒 方向 总数 终点对 终点率 两档终点对 首触对 首触反 未触 两档触线 提前机会 提前且对 平均毛基点 净基点 压力基点 待核数',
        ([PHASE[r.window],MODEL[r.method],r.lag,SIDE[r.side],r.n,r.right,r.right_rate,r.both_end,r.same,
          r.opposite,r.none,r.activity,r.launch,r.early_both,r.gross_bp,r.net_bp,r.stress_bp,r.flag]
         for r in summary.itertuples()),{1:17},{6:FRACTION,14:BASIS,15:BASIS,16:BASIS})
    p.table('月度','UTC 逐月表现    /    确认是否达到月均和每月目标',
        '按照时间锚所在自然月归组。3、6 分钟为同一批提醒，不能将两行相加。',
        '月份 时段 方法 延时秒 条数 终点对 终点率 多单数 多终点对 空单数 空终点对 两档触线 提前机会 提前且对 净基点',
        ([r.month,PHASE[r.window],MODEL[r.method],r.lag,r.n,r.right,r.right_rate,r.long_n,r.long_right,
          r.short_n,r.short_right,r.activity,r.launch,r.early_both,r.net_bp] for r in data('results/monthly.csv.gz').itertuples()),
        {0:14,2:17},{6:FRACTION,14:BASIS})
    p.table('漏报','独立波段    /    触发前 5 至 30 分钟已收到',
        '按触发分钟第 0 秒或第 59 秒模拟。方向为市场波段方向，分母为波段数。',
        '时段 方法 延时秒 触发秒 方向 波段数 同向 反向 无提醒 同向覆盖',
        ([PHASE[r.window],MODEL[r.method],r.lag,r.edge,SIDE[r.side],r.waves,r.hits,r.wrong,r.miss,r.share]
         for r in data('results/recall.csv').itertuples()),{1:17},{9:FRACTION})
    p.table('逐秒','T 后第 180 至 360 秒收到    /    每秒重新核对起点和终点',
        '待核下限和上限分别假设待核记录全错和全对。全秒都对为整段内不论何时收到都对的条数。',
        '时段 方法 延时秒 条数 终点对 终点率 待核下限 待核上限 全秒都对',
        ([PHASE[r.window],MODEL[r.method],r.lag,r.n,r.right,r.right/r.n,r.low,r.high,r.robust]
         for r in data('results/seconds.csv.gz').itertuples()),{1:17,6:18,7:18,8:18},{5:FRACTION})
    p.table('重启核验','模拟丢失排名历史    /    只影响 W 的复现测试',
        '每次按 UTC 月初模拟，逐条恢复另列。遗漏和额外数量均相对原 W 清单。',
        '时段 恢复方式 候选数 历史数变化 原因变化 发出 共同发出 额外 遗漏 热身',
        ([PHASE[r.window],RESTART[r.mode],r.candidates,r.changed_hist,r.changed_reason,r.send,r.same_send,
          r.extra,r.miss,r.under20] for r in data('recovery/results/totals.csv').itertuples()),{1:19,3:17})
    q=data('ranking/results/summary.csv').query("section=='all' and sample=='all'")
    p.table('排序','同月、同来源、同方向的正反例配对    /    仅作解释',
        '机会内判对为事后条件。95% 区间按月重抽，配对会重用候选。W-V 等表示两个排序指标之差。',
        '时段 目标 分数 候选数 有配对候选 正例数 配对数 AUC或差 下界 上界 有效重抽',
        ([PHASE[r.window],TARGET[r.metric],r.score,r.n,r.paired_n,r.positive,r.pairs,r.value,r.low,r.high,r.valid_draws]
         for r in q.itertuples()),{1:20},{7:'0.0000',8:'0.0000',9:'0.0000'})


def create(out):
    verify('LOCK','RESULTS','RANK_RESULTS','RESTART_RESULTS')
    check(not out.exists(),'existing workbook')
    with xlsxwriter.Workbook(str(out),{'strings_to_urls':False,'strings_to_formulas':False}) as wb:
        wb.set_properties(dict(title='BTCUSDT 永续 · RG16 提前提醒时机',author='BTC Research',created=datetime(2026,12,27)))
        p=Pages(wb)
        cover(p)
        details(p)
        exports(p)


if __name__=='__main__':
    create(Path(sys.argv[1]))
