"""Create a small, self-contained, read-only research workbook from the published files."""
from datetime import datetime
from pathlib import Path
import sys
import zipfile

import numpy as np
import openpyxl
import pandas as pd
import xlsxwriter

ROOT=Path(__file__).resolve().parent
DATES=['2023-12 至 2025-11','2025-12 至 2026-11','2023-12 至 2026-11']
PERIOD=dict(zip(['prior','published_year','full'],DATES))
DIRECTION={0:'合计',1:'看多',-1:'看空'}
GROUP={'all':'原提醒','kept':'保留','skipped':'取消'}
CAUSE={'ok':'通过','gap':'编号跳号','late':'超时','unbracketed':'缺相邻成交','outside':'价量不符'}
FILL={'ahead':'已走出','against':'逆向','inside':'区间内','missing':'缺报价'}
DELAY=[15,45,75,89]


def public(name):
    return pd.read_csv(ROOT/name)


def split_mark(row):
    if not row.known:
        return '缺测'
    if row.flat:
        return '持平'
    return '对' if row.right else '错'


def iso(ts):
    return pd.Timestamp(int(ts),unit='ms').to_pydatetime() if pd.notna(ts) else None


def generate(path):
    if path.exists():
        raise FileExistsError(path)
    book=xlsxwriter.Workbook(path,{'strings_to_urls':False,'strings_to_formulas':False})
    book.set_properties({'title':'BTC 永续历史模拟 · 送达后方向复核','author':'BTC 模拟研究',
                         'created':datetime(2026,12,26),'comments':'仅供历史研究。全部时间为 UTC。'})
    base=dict(font_name='Microsoft YaHei',font_size=10,valign='vcenter',font_color='#193249')
    def fmt(**extra):
        return book.add_format({**base,**extra})
    title=fmt(bg_color='#102D45',font_color='#FFFFFF',font_size=15,bold=True,indent=1)
    info=fmt(font_color='#315169',bg_color='#E9F1F6',indent=1)
    header=fmt(bg_color='#17695F',font_color='#FFFFFF',bold=True,align='center',text_wrap=True)
    styles={}
    for i,color in enumerate(['#FFFFFF','#F2F7FA']):
        for key,code in [('text','General'),('int','#,##0'),('price','#,##0.00'),
                         ('pct','0.00%'),('bp','+0.00;-0.00;0.00'),('time','yyyy-mm-dd hh:mm'),
                         ('ms','yyyy-mm-dd hh:mm:ss.000'),('id','0')]:
            styles[i,key]=fmt(bg_color=color,num_format=code,align='center')
    teal=fmt(bg_color='#DAF3E8',font_color='#085D49',bold=True,align='center')
    red=fmt(bg_color='#FBE8E4',font_color='#903B34',align='center')
    muted=fmt(bg_color='#EDEFF2',font_color='#647080',align='center')
    def sheet(name,heading,sub,cols,values,freeze=2,highlights=()):
        ws=book.add_worksheet(name)
        ws.hide_gridlines(2)
        ws.set_zoom(90)
        ws.set_tab_color('#167264' if name in ('分时复核','逐条判断') else '#466684')
        ws.set_landscape()
        ws.fit_to_pages(1,0)
        ws.repeat_rows(0,2)
        ws.set_row(0,34)
        ws.set_row(1,26)
        ws.set_row(2,34)
        ws.merge_range(0,0,0,len(cols)-1,heading,title)
        ws.merge_range(1,0,1,len(cols)-1,sub,info)
        for j,(text,width,kind) in enumerate(cols):
            ws.set_column(j,j,width)
            ws.write(2,j,text,header)
        for k,row in enumerate(values):
            assert len(row)==len(cols)
            ws.set_row(3+k,21)
            for j,value in enumerate(row):
                style=styles[k%2,cols[j][2]]
                if pd.isna(value):
                    ws.write_blank(3+k,j,None,style)
                    continue
                if isinstance(value,np.generic):
                    value=value.item()
                ws.write(3+k,j,value,style)
        ws.autofilter(2,0,2+len(values),len(cols)-1)
        ws.freeze_panes(3,freeze)
        for j in highlights:
            for token,color in [('对',teal),('错',red),('缺测',muted),('持平',muted)]:
                ws.conditional_format(3,j,2+len(values),j,dict(type='cell',criteria='==',value='"'+token+'"',format=color))
        ws.set_footer('&LBTCUSDT   /   历史模拟   /   UTC&R&P   /   &N')
        return ws

    summary=public('clock_result/summary.csv')
    calc=public('clock_result/latency.csv')
    valid=public('clock_result/cancel.csv')
    series=public('clock_prices/ledger.csv.gz')
    trigger=public('received.csv')
    m=public('clock_result/monthly.csv')
    intervals=public('clock_result/robust.csv')
    assert len(series)==4620 and len(trigger)==1155
    groups=['full','prior','published_year']
    rows=[]
    for cohort in groups:
        for r in summary[summary.span==cohort].itertuples():
            rows.append([PERIOD[r.span],DIRECTION[r.side],r.clock,GROUP[r.group],r.n,r.monthly,r.right,r.accuracy,
                         r.unknown,r.known_only,r.upper,r.fade,r.F,r.five,r.gross,r.net,r.stress,r.net_n])
    sheet('分时复核','01    BTCUSDT 永续   /   收到后 30 分钟，方向对了几次',
          '历史模拟 · 原 S 共 1,155 条。缺价和持平保留在分母。前两年为新增单笔复核，末年此前已公布。口径见最后一页。',
          [('UTC 区间',25,'text'),('判断',10,'text'),('延迟秒',10,'int'),('清单',12,'text'),('提醒',10,'int'),
           ('月均',10,'price'),('正确',10,'int'),('准确率',12,'pct'),('缺测',9,'int'),('仅已核价',13,'pct'),
           ('缺测全对上限',16,'pct'),('简单回撤对',14,'int'),('移除现货对',14,'int'),('同向≥5 bp',14,'int'),
           ('平均毛幅 bp',14,'bp'),('净幅 bp',11,'bp'),('压力净幅 bp',16,'bp'),('费用可核',12,'int')],rows)
    order=series.sort_values(['t','clock'])
    lookup=order.set_index(['t','clock'])
    records=[]
    for r in trigger.itertuples():
        q=lookup.loc[r.t]
        v=q.loc[89]
        marks=[split_mark(q.loc[d]) for d in DELAY]
        records.append([iso(r.t),DIRECTION[r.side],marks[-1],v.entry_cents/100,v.exit_cents/100,v.gross,v.net,
                        '保留' if r.keep else '取消',*marks[:-1],int(all(e=='对' for e in marks)),
                        int(q.five.sum()==4),r.reference/100,r.observed/100 if r.observed>0 else None,
                        FILL[r.state],r.t])
    sheet('逐条判断','02    原始提醒   /   按时间查每条判断',
          '各延迟独立计分。第一分钟取消仅能用于 89 秒栏。起价和终价取原始单笔，净幅含两端各 7 bp 和资金费。',
          [('T 时刻 UTC',23,'time'),('判向',9,'text'),('89 秒',10,'text'),('起价 USDT',16,'price'),
           ('30 分后 USDT',17,'price'),('毛幅 bp',12,'bp'),('净幅 bp',12,'bp'),('首分钟复核',14,'text'),
           ('15 秒',10,'text'),('45 秒',10,'text'),('75 秒',10,'text'),('四次全对 1/0',15,'int'),
           ('四次均≥5 bp',16,'int'),('T 参考价',15,'price'),('首分钟收盘',16,'price'),
           ('首分钟状态',14,'text'),('T 毫秒时间戳',19,'id')],records,highlights=[2,8,9,10])
    months=[]
    for month,a in m.groupby('month'):
        n=a.n.sum()
        k=a.kept.sum()
        z=series[(series.clock==89)&(pd.to_datetime(series.t,unit='ms').dt.strftime('%Y-%m')==month)]
        assert n==len(z) and z.right.sum()==a.correct.sum()
        u=a[a.side==1].iloc[0]
        v=a[a.side==-1].iloc[0]
        months.append([month,n,a.correct.sum(),a.correct.sum()/n if n else None,n-z.known.sum(),u.n,u.correct,
                       v.n,v.correct,k,a.hits.sum(),a.hits.sum()/k if k else None,a.lost.sum(),
                       a.expected.sum(),z.net.mean(),z.stress.mean()])
    sheet('逐月统计','03    89 秒   /   36 个自然月',
          '等量预期按当月多、空分别计算后相加。每条原提醒均计一次，取消后不补发。净幅列采用原始提醒。',
          [('月份 UTC',16,'text'),('原提醒',11,'int'),('判对',10,'int'),('准确率',12,'pct'),('缺测',10,'int'),
           ('多头数',11,'int'),('多头对',11,'int'),('空头数',11,'int'),('空头对',11,'int'),
           ('保留',11,'int'),('保留对',11,'int'),('保留准确率',15,'pct'),('取消中对',13,'int'),
           ('等量预期对',15,'price'),('原净幅 bp',13,'bp'),('压力净幅 bp',15,'bp')],months,1)
    diffs=[]
    for period in groups:
        for r in calc[calc.span==period].itertuples():
            c=valid[(valid.span==period)&(valid.side==r.side)].iloc[0]
            v=intervals[(intervals.span==period)&(intervals.side==r.side)].iloc[0]
            diffs.append([PERIOD[period],DIRECTION[r.side],r.n,r.paired,r.at15,r.entry_only,r.at89,r.delta,r.low,
                          r.high,r.gain,r.loss,v.priced,v.all_right,v.all_five,c.kept,c.right,c.lost,
                          c.delta,c.low,c.high])
    sheet('延迟与取舍','04    同一批提醒   /   延迟与首分钟取消',
          '只移起点固定 15 秒对应的终点。差值为准确率之差，区间按整月重抽并校正两项比较。四次全对统计在原分母上。',
          [('UTC 区间',25,'text'),('方向',10,'text'),('原提醒',11,'int'),('配对',10,'int'),
           ('15 秒对',12,'int'),('只移起点对',14,'int'),('89 秒对',12,'int'),('变慢差',11,'pct'),
           ('区间下限',13,'pct'),('区间上限',13,'pct'),('错变对',11,'int'),('对变错',11,'int'),
           ('四次可核',13,'int'),('四次全对',13,'int'),('均达 5 bp',13,'int'),
           ('保留',10,'int'),('保留对',11,'int'),('漏掉正确',13,'int'),
           ('比等量差',13,'pct'),('区间下限',13,'pct'),('区间上限',13,'pct')],diffs)
    samples=[]
    for r in order.itertuples():
        samples.append([iso(r.t),DIRECTION[r.side],r.clock,split_mark(r),iso(r.entry_ms),r.entry_cents/100,
                        CAUSE[r.issue_in],iso(r.exit_ms),r.exit_cents/100,CAUSE[r.issue_out],
                        r.gross,r.net,r.stress,r.side*r.fund,r.t])
    sheet('核价明细','05    4,620 个价格窗口   /   毫秒时间与未确认原因',
          '每条提醒保留四个时点。空白的金额或时间未能核实，资金支出为正、收入为负。',
          [('T 时刻 UTC',23,'time'),('判向',10,'text'),('延迟秒',10,'int'),('方向结果',12,'text'),
           ('起始成交 UTC',29,'ms'),('起价',15,'price'),('起价核验',15,'text'),
           ('终点成交 UTC',29,'ms'),('终价',15,'price'),('终价核验',15,'text'),
           ('毛幅 bp',12,'bp'),('净幅 bp',12,'bp'),('压力净幅 bp',16,'bp'),('资金费 bp',14,'bp'),
           ('T 毫秒时间戳',19,'id')],samples,highlights=[3])
    glossary=[
        ['研究对象','币安 BTCUSDT U 本位永续历史价格。无账户、真实订单或真实推送。'],
        ['时间基准','全部为 UTC。T 为触及四小时边界并越线后的第五根完整分钟结束时刻。'],
        ['原 S','多空分开拟合。永续价格、主动成交、试探形态、现货与价差。分数只用于排序。'],
        ['时间隔离','2021-12 起训练，2023-06 起校准，2023-12 起计分，训练与后段之间各隔一整天。'],
        ['方向','延迟后取首笔，30 分钟后再取首笔。严格同向算对。仅为研究期限，退出时机由使用者决定。'],
        ['核价','同一目标分钟内须有紧邻编号的前后成交，等待不超过 5 秒，价格须在分钟高低范围内。'],
        ['缺价','缺测或平价保留原提醒分母，按未判对计。只算可核价和缺测全对额外列出，不能替代主项。'],
        ['月均','以全部自然月为分母，多空按原方向统计。每条原提醒之间至少 60 分钟。'],
        ['取消','若第一个新分钟已沿原方向移动至少 5 bp 就取消，无量同样取消。89 秒时仍留 29 秒。'],
        ['比较','同一月、同一方向按保留比例计算随机少发的预期。延迟比较只用两端都能核价的共同样本。'],
        ['单位','1 bp 等于 0.01%。净幅按进出各 7 bp，压力测试按各 15 bp，两者均计跨结算资金费。'],
        ['历史限制','历史行情已多轮使用。前两年只新增了单笔价格证据，尚不能证明未来准确率。'],
        ['数据来源','币安公开归档 data.binance.vision，逐包 SHA-256 记录及独立复算见同目录。']]
    sheet('指标说明','06    如何阅读这份历史记录','研究代码与复核见 sin199/btc-v18 的 research/failed-auction-5ec3701 分支。',
          [('字段',18,'text'),('含义',112,'text')],glossary,1)
    book.close()


def verify(path):
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        assert not any('externalLink' in key for key in z.namelist())
    book=openpyxl.load_workbook(path,read_only=True,data_only=True)
    assert book.sheetnames==['分时复核','逐条判断','逐月统计','延迟与取舍','核价明细','指标说明']
    assert [s.max_row-3 for s in book]==[54,1155,36,9,4620,13]
    rows=list(book['逐条判断'].iter_rows(min_row=4,values_only=True))
    summary=public('clock_result/summary.csv')
    for s,col in [(15,8),(45,9),(75,10),(89,2)]:
        ref=summary.query("span=='full' and side==0 and clock==@s and group=='all'").iloc[0]
        assert sum(r[col]=='对' for r in rows)==ref.right
        assert sum(r[col]=='缺测' for r in rows)==ref.unknown
    monthly=list(book['逐月统计'].iter_rows(min_row=4,values_only=True))
    assert sum(r[1] for r in monthly)==len(rows)
    assert sum(r[2] for r in monthly)==sum(r[2]=='对' for r in rows)
    assert sum(r[9] for r in monthly)==sum(r[7]=='保留' for r in rows)
    ledger=public('clock_prices/ledger.csv.gz').sort_values(['t','clock'])
    for row,r in zip(book['核价明细'].iter_rows(min_row=4,values_only=True),ledger.itertuples(),strict=True):
        assert (row[14],row[2],row[3])==(r.t,r.clock,split_mark(r))
        for j,t,amt in [(4,r.entry_ms,r.entry_cents),(7,r.exit_ms,r.exit_cents)]:
            assert row[j]==iso(t)
            assert (row[j+1] is None if pd.isna(amt) else abs(row[j+1]-amt/100)<1.e-8)
    book.close()
    print('verified six worksheets, 1155 records and 4620 clock windows')


if __name__=='__main__':
    assert __debug__
    dest=Path(sys.argv[1])
    generate(dest)
    verify(dest)
