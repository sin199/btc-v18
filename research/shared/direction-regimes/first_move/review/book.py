"""Deterministic, filterable offline reader. No network access, macros or formulas."""
from datetime import datetime,timedelta
from pathlib import Path
import sys

import pandas as pd
import xlsxwriter
from premium.files import check
from ..train import ROOT,verify

NAVY='#122F42'
TEAL='#006F64'
RUST='#A3421A'
MUTED='#496475'
LIGHT='#F1F6F7'
FACE='Microsoft YaHei'
STAGE={'primary':'主窗','recent':'近期','early':'早期'}
SIDES={'all':'全部','long':'多','short':'空'}
TEST={'first':'首触','end':'终点','early':'严格提前','joint':'首触且终点'}
MODEL={'O':'原判断 O','E':'学终点 E','J':'学首触 J','long':'固定多','short':'固定空',
       'move15':'顺 15 分','reverse15':'逆 15 分','move1':'顺首分钟','reverse1':'逆首分钟'}
RANK={('H','primary'):0,('H','recent'):1,('P','primary'):2,('P','recent'):3,('P','early'):4}
STAMP='yyyy-mm-dd hh:mm'
FRACTION='0.00%'
PRICE='#,##0.00'
BASIS='0.00;[Red]-0.00;0.00'


def rows(file):
    a=pd.read_csv(ROOT/file)
    a['rank']=[RANK[k] for k in zip(a.panel,a.window,strict=True)]
    keys=[k for k in ['rank','t','month','lag','model','side','edge_s','metric','test'] if k in a]
    return a.sort_values(keys).itertuples(index=False)


class Pages:
    def __init__(self,wb):
        self.wb=wb
        self.formats={}
        self.title=self.fmt(bg_color=NAVY,font_color='white',font_size=15,bold=True,align='left',indent=1)
        self.band=self.fmt(bg_color=TEAL,font_color='white',bold=True)
        self.explain=self.fmt(bg_color=LIGHT,font_color=MUTED,align='left',indent=1)
        self.warn=self.fmt(font_color=RUST,bg_color='#FDF0E9',bold=True)
        self.good=self.fmt(font_color=TEAL,bg_color='#E4F5EF',bold=True)

    def fmt(self,**settings):
        key=tuple(sorted(settings.items()))
        if key not in self.formats:
            cfg=dict(font_name=FACE,font_size=10,font_color=NAVY,align='center',valign='vcenter')
            self.formats[key]=self.wb.add_format({**cfg,**settings})
        return self.formats[key]

    def tab(self,key):
        s=self.wb.add_worksheet(key)
        s.hide_gridlines(2)
        s.set_zoom(90)
        s.set_tab_color(TEAL if key in ('读我','主组改错','逐条3分','逐条6分') else NAVY)
        s.set_landscape()
        s.fit_to_pages(1,0)
        s.set_footer('&L币安 BTCUSDT 永续   /   RG15 历史模拟&R&P / &N')
        return s

    def table(self,name,title,note,labels,data,widths=None,styles=None,freeze=3):
        widths=widths or {}
        styles=styles or {}
        headers=labels.split()
        s=self.tab(name)
        for i,k in enumerate(headers):
            s.set_column(i,i,widths.get(i,max(12,len(k)*2+4)))
        end=len(headers)-1
        s.merge_range(0,0,0,end,title,self.title)
        s.merge_range(1,0,1,end,note,self.explain)
        s.set_row(0,35)
        s.set_row(1,26)
        s.set_row(2,27)
        s.write_row(2,0,headers,self.band)
        count=0
        for n,values in enumerate(data,3):
            check(len(values)==len(headers),'header size '+name)
            s.set_row(n,19)
            for i,v in enumerate(values):
                fmt=self.fmt(num_format=styles.get(i,'General'),bg_color=LIGHT if n%2==0 else '#FFFFFF')
                if isinstance(v,str) and v in ['改错','改对']:
                    fmt=self.warn if v=='改错' else self.good
                if pd.isna(v):
                    s.write_blank(n,i,None,fmt)
                else:
                    s.write(n,i,v,fmt)
            count+=1
        check(count>0,name)
        s.freeze_panes(3,freeze)
        s.autofilter(2,0,2+count,end)
        s.repeat_rows(0,2)
        print(name,count)

    def cover(self):
        s=self.tab('读我')
        s.set_column(0,0,16)
        s.set_column(1,6,15)
        s.set_zoom(95)
        s.freeze_panes(3,1)
        s.set_portrait()
        s.fit_to_pages(1,1)
        def note(i,t,style=None):
            s.set_row(i,25)
            s.merge_range(i,0,i,6,t,style or self.explain)
        note(0,'RG15   /   开仓方向与首触    •    币安 BTCUSDT 永续',self.title)
        s.set_row(0,39)
        note(1,'历史模拟    2023.12 至 2026.05    主组 H    603 条    月均 20.1 条    未达到方向 70%')
        note(2,'同一批提醒    •    从约定收到时刻起观察 30 分钟，走平、缺价计入分母。',self.explain)
        s.set_row(3,28)
        s.write_row(3,0,['方法','延时','终点正确','终点率','首触正确','严格提前','均净基点'],self.band)
        stats=pd.read_csv(ROOT/'results/summary.csv')
        x=stats.query("panel=='H' and window=='primary' and side=='all'").set_index(['model','lag'])
        for j,code in enumerate(['O','E','J']):
            for z,d in enumerate([180,360]):
                r=x.loc[(code,d)]
                check(r.n==603 and r.end_rate<.7,'fixed cover')
                ix=4+j*2+z
                s.set_row(ix,25)
                values=[MODEL[code],str(d//60)+' 分钟',r.right,r.end_rate,r.same,r.early,r.net_bp]
                for k,v in enumerate(values):
                    f=self.fmt(bg_color=LIGHT if j%2==0 else '#FFFFFF',bold=k in [0,3],
                               font_color=[TEAL,NAVY,RUST][j],num_format={3:FRACTION,6:BASIS}.get(k,'General'))
                    s.write(ix,k,v,f)
        note(11,'结论    •    保留原判断作对照，不采用首触训练替换方向。',self.warn)
        note(12,'3 分钟档改了 344 次方向，终点改对 137 条、改错 207 条。首触改对 78 条、改错 93 条。')
        note(13,'“主组改错”列出这 207 条。逐条表可按组、时段、终点变化或首触变化筛选。')
        note(14,'首触指先走出 ±0.20% 的一侧。方向先走对再反转，可能终点仍错。未触不计对。')
        note(15,'严格提前还要求收到前未触线，收到 5 分钟后才首次同向触线且终点同向。')
        note(16,'成本按每端 7 基点并计资金费，另列 15 基点压力。基点为万分之一，仅有报价时计均值。')
        note(17,'时间锚 T 按 UTC 分月。北京为 UTC+8。模拟在 T 后 3、6 分钟收到，真实延时未知。')
        note(18,'H 是旧筛选时点。P 是另一套量价时点，两组分开。O、E、J 分别为旧判、学终点、学首触。')
        note(19,'早期为 2021.12 至 2023.11，仅 P。近期为 2026.06 至 11。历史多次使用，不代表实盘表现。')
        note(20,'两档上限允许事后选方向。逐秒页中同一提醒的 181 秒不能当独立样本。')
        note(21,'数据来自 Binance Vision 公开逐笔与分钟线。无交易账户、实盘委托或实际送达记录。')
        note(23,'检查顺序     主组改错   /   逐条   /   月度   /   分组   /   漏报   /   两档上限   /   逐秒',self.band)


def change(a,b,key):
    if a.direction==b.direction:
        return '未改'
    if getattr(a,key)==getattr(b,key):
        return '均未中'
    return '改对' if getattr(b,key) else '改错'


def detail():
    z=pd.read_csv(ROOT/'results/ledger.csv.gz')
    g=z[z.model.isin(['O','E','J'])].copy()
    g['rank']=[RANK[k] for k in zip(g.panel,g.window,strict=True)]
    g=g.sort_values(['rank','t','lag','model'])
    record={180:[],360:[]}
    for (_,t,d),q in g.groupby(['rank','t','lag'],sort=False):
        e,j,o=q.itertuples(index=False)
        check((e.model,j.model,o.model)==('E','J','O'),'paired roster')
        utc=datetime(1970,1,1)+timedelta(milliseconds=int(t))
        def side(r):
            return '多' if r.direction==1 else '空'
        def status(r):
            if r.missing:
                return '缺价'
            if r.flat:
                return '走平'
            return '对' if r.right else '错'
        def first(r):
            if r.no_entry:
                return '缺价'
            if r.same:
                return '先对'
            if r.opposite:
                return '先反'
            return '未触' if r.none else '双触'
        record[d].append([utc,j.panel,STAGE[j.window],side(o),side(j),change(o,j,'right'),change(o,j,'same'),
            status(o),status(j),first(o),first(j),j.entry/100 if j.entry else None,j.end/100 if j.end else None,
            j.hit_sec if j.hit_sec>=0 else None,'是' if j.early else '否',side(e),status(e),first(e),
            o.net_bp,j.net_bp,j.stress_bp,utc+timedelta(hours=8)])
    return record


def populate(pages):
    pages.cover()
    data=detail()
    wrong=[z for z in data[180] if z[1:3]==['H','主窗'] and z[5]=='改错']
    check(len(wrong)==207,'known adverse flips')
    labels='锚点UTC 组 窗口 O向 J向 终点变化 首触变化 O终点 J终点 O首触 J首触 收到价 终点价 首触秒 J提前 E向 E终点 E首触 O净基点 J净基点 J压力基点 锚点北京'
    for key,title,sample in [('主组改错','主窗 H   /   3 分钟收到，原本正确而 J 改错的 207 条',wrong),
                             ('逐条3分','全量   /   T 后 3 分钟收到',data[180]),
                             ('逐条6分','全量   /   T 后 6 分钟收到',data[360])]:
        pages.table(key,title,'变化以 J 对 O 计算。价格单位 USDT，首触秒自收到时起算，未触或缺价留空。J 提前为严格提前。',labels,
                    sample,{0:23,11:15,12:15,21:23},{0:STAMP,11:PRICE,12:PRICE,18:BASIS,19:BASIS,20:BASIS,21:STAMP},1)
    labels='月份UTC 组 窗口 方法 延时秒 总数 终点对 终点率 首触对 首触反 未触 严格提前 多单数 多终点对 空单数 空终点对 均净基点'
    pages.table('月度','逐月    /    各方法单列','月份按时间锚点 UTC。只列 O、E、J。多单、空单分别计数。',labels,
        ([r.month,r.panel,STAGE[r.window],MODEL[r.model],r.lag,r.n,r.right,r.end_rate,r.same,r.opposite,r.none,r.early,
          r.long_n,r.long_right,r.short_n,r.short_right,r.net_bp] for r in rows('results/monthly.csv.gz') if r.model in ('O','E','J')),
        {0:15,3:16},{7:FRACTION,16:BASIS})
    labels='组 窗口 方法 延时秒 方向 总数 终点对 终点率 首触对 首触反 未触 双触 缺首价 未判 已触单侧 触后对率 严格提前 两档终点对 毛基点 净基点 压力基点'
    pages.table('分组','按模型与多空拆分    /    包含六种简单对照','触后对率仅在已触单侧的提醒中计算。基点按可计价的提醒取均值。',labels,
        ([r.panel,STAGE[r.window],MODEL[r.model],r.lag,SIDES[r.side],r.n,r.right,r.end_rate,r.same,r.opposite,r.none,r.tie,
          r.no_entry,r.abstain,r.resolved,r.first_if_resolved,r.early,r.both_end,r.gross_bp,r.net_bp,r.stress_bp]
         for r in rows('results/summary.csv')),{2:18},{7:FRACTION,15:FRACTION,18:BASIS,19:BASIS,20:BASIS})
    pages.table('漏报','独立行情覆盖    /    提前 5 至 30 分钟','触发秒为触线分钟的第 0 或 59 秒。漏报指没有已判方向的提醒。按波段方向分组。',
        '组 窗口 方法 延时秒 触发秒 方向 波段数 同向 反向 漏报 同向覆盖',
        ([r.panel,STAGE[r.window],MODEL[r.model],r.lag,r.edge_s,SIDES[r.side],r.waves,r.same,r.opposite,r.miss,r.recall]
         for r in rows('results/recall.csv')),{2:18},{10:FRACTION})
    pages.table('两档上限','事后上界    /    不作信号','两延迟共用方向，假设知道未来。从原名单任选月均 20 条，新时点每条假设两档都能判对。',
        '组 窗口 指标 总数 均可同向 仅快 仅慢 冲突 皆无 全留上限 上限率 月均20条 需对 最多对 至少换入 最多可留达70%',
        ([r.panel,STAGE[r.window],TEST[r.test],r.n,r.both,r.fast_only,r.slow_only,r.conflict,r.neither,r.at_n,
          r.rate_at_n,r.minimum,r.need70,r.at_min,r.ideal_new_at_min,r.max_keep70] for r in rows('bounds/results/summary.csv')),
        {2:19,11:17,15:23},{10:FRACTION})
    pages.table('逐秒','模拟送达    /    同一批提醒，统一移动接收时刻','下列是各方向正确数。差值为 J 减 O。最强简单对照按当秒六种规则取最大值。',
        '组 窗口 指标 延时秒 总数 原判断O 学终点E 学首触J J减O 最强简单 固定多 固定空 顺15分 逆15分 顺首分 逆首分',
        ([r.panel,STAGE[r.window],TEST[r.metric],r.lag,r.n,r.O,r.E,r.J,r.J-r.O,r.best,r.long,r.short,r.move15,
          r.reverse15,r.move1,r.reverse1] for r in rows('delay/results/seconds.csv.gz')))


def create(out):
    verify('RESULTS','BOUND_RESULTS','DELAY_RESULTS')
    check(not out.exists(),'existing workbook')
    with xlsxwriter.Workbook(str(out),{'strings_to_urls':False,'strings_to_formulas':False}) as wb:
        wb.set_properties(dict(title='BTCUSDT 永续 · RG15 开仓方向研究',author='BTC Research',created=datetime(2026,12,27)))
        populate(Pages(wb))


if __name__=='__main__':
    create(Path(sys.argv[1]))
