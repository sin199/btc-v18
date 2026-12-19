"""Build and read back a Chinese, offline, fixed-value research workbook."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import re
import sys
from zipfile import ZipFile, ZIP_DEFLATED
import numpy as np
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter as letter
from openpyxl.chart import LineChart, Reference

from signals import HERE, ORIGIN, STEP, inputs

R = HERE/'results'
NAVY, TEAL, BLUE, INK = '102641','007D76','235582','19344D'
WHITE, GREY, RED = 'FFFFFF','536779','B4363B'
CASH = '#,##0.00;[Red](#,##0.00);0.00'
PCT = '0.00%;[Red](0.00%);0.00%'
TIME = 'mm-dd hh:mm'
MODES = dict(m30='30 分钟',m60='60 分钟',h4='4 小时',bracket='固定止损与 2R 止盈',trail='移动止损')
RULES = dict(all_signals='不加过滤',long='只做多',short='只做空',trend='顺势',range_adx='低 ADX 震荡',
    flow='主动量同向',volume='放量',flow_volume='放量且主动量同向',oi_up='增仓',funding='费率偏移有利',
    uncrowded='两类多空比均不拥挤',breakout='收盘突破',sweep='反侧刺穿收回',avoid_false='剔除同侧假突破',
    v21_trend='V21 双所同向',v21_short='V21 有效空单共振',v21_veto='避开 V21 有效反向空单',
    trend_flow='顺势且放量同向',oi_flow='增仓且主动量同向',funding_crowd='费率及拥挤均支持',
    break_flow='突破且放量同向',sweep_flow='扫回且主动量同向',vote='五项取三及排除假突破',ridge='岭回归')
PHASE = dict(fit='前 30 天',fold_1='选型一',fold_2='选型二',test='末 30 天',full='全 90 天',post='补充 3 天')

DIRECTION = {1:'多',-1:'空',0:'合计'}
OUT = dict(target='止盈',stop='止损',expiry='到期')
LOCAL = timezone(timedelta(hours=8))
wb = Workbook()
wb.remove(wb.active)
wb.properties.creator = 'BTC research/shared'
wb.properties.title = 'BTC 永续 | V15 入场与退出复核'
wb.properties.created = datetime(2026,12,19)
read = lambda file: pd.read_csv(R/(file+'.csv'))


def stamp(t):
    return datetime.fromtimestamp(t/1000,LOCAL).replace(tzinfo=None)


def style(c,fg=INK,bg=WHITE,bold=False,size=10,align='left'):
    c.font = Font(name='Microsoft YaHei',size=size,color=fg,bold=bold)
    c.fill = PatternFill('solid',fgColor=bg)
    c.alignment = Alignment(horizontal=align,vertical='center',indent=1 if align!='center' else 0)


def band(ws,row,span,text,bg,fg=WHITE,size=11,height=26):
    ws.merge_cells(start_row=row,end_row=row,start_column=1,end_column=span)
    style(ws.cell(row,1,text),fg,bg,True,size)
    ws.row_dimensions[row].height = height


def table(name,heading,note,headers,widths,rows,formats,freeze='B5',focus=(),tint=BLUE):
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 85
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.sheet_properties.tabColor = tint
    ws.page_setup.orientation = 'landscape'
    ws.page_setup.fitToWidth,ws.page_setup.fitToHeight = 1,0
    ws.print_title_rows = '1:4'
    span = len(headers)
    assert len(widths)==len(formats)==span
    band(ws,1,span,heading,NAVY,size=15,height=35)
    band(ws,2,span,note,'E6F2F6',BLUE,10,25)
    ws.row_dimensions[3].height = 5
    for j,(w,title) in enumerate(zip(widths,headers),1):
        ws.column_dimensions[letter(j)].width = w
        style(ws.cell(4,j,title),WHITE,tint,True,10,'center')
    ws.row_dimensions[4].height = 25
    for idx,record in enumerate(rows,5):
        assert len(record)==span
        highlight = idx-5 in focus
        ws.row_dimensions[idx].height = 21
        for j,(val,fmt) in enumerate(zip(record,formats),1):
            if pd.isna(val):
                val = None
            c = ws.cell(idx,j,val)
            if fmt:
                c.number_format=fmt
            colour = RED if val=='未通过' else TEAL if highlight or val in ('成交','通过') else INK
            bg = 'D9F5EE' if highlight else 'F1F6FA' if idx%2==0 else WHITE
            style(c,colour,bg,highlight,10,'right' if fmt else 'left')
    ws.auto_filter.ref = f'A4:{letter(span)}{ws.max_row}'
    ws.freeze_panes=freeze
    return ws


def overview():
    v,ext = read('verdict'),read('extended')
    rows = []
    def push(name,x):
        rows.append([name,x.n,x.win_pct/100,x.payoff,x['mean']/10,x.total,x.stress,x.drawdown,x.loss_run])
    for k,label in [(0,'锁定'),(2,'不过滤'),(1,'延迟'),(3,'币安重训'),(6,'OKX')]:
        push('末段 · '+label,v.iloc[k])
    for k,label in enumerate(['90 天 · 锁定','90 天 · 不过滤','补充 3 天 · 锁定','补充 3 天 · 不过滤']):
        push(label,ext.iloc[k])
    ws = table('结论','BTC 永续    /    V15 入场与退出复核     ·     未通过升级条件',
        '每笔名义 1,000 USDT，单仓。盈利和已平仓回撤单位为 USDT，红色括号表示负数。末段为 2026 年 11 月 16 日至 12 月 15 日。',
        ['回放场景','成交数','净胜率','盈亏比','每笔净额','累计净额','压力净额','最大回撤','最长连亏'],
        [26,12,14,12,15,16,16,16,14],rows,[None,'0',PCT]+[CASH]*5+['0'],focus=(0,5),tint=TEAL)
    band(ws,15,9,'为什么不升级    /    13 项中有两项未通过',NAVY)
    ci = read('intervals')
    for i,label in enumerate(['锁定规则','相对同退出、不加过滤的增量']):
        x = ci.iloc[i]
        band(ws,16+i,9,f"{label}    日均 {x['mean']:+.2f} USDT，97.5% 重抽区间 [{x.lower:+.2f}, {x.upper:+.2f}]。下界未高于零。",'FFF0EB',RED)
    band(ws,19,9,'怎样读这份表    /    仅用于历史复核',NAVY)
    for j,msg in enumerate([
        '锁定条件为 15 分钟成交量至少达到基准的 1.5 倍，且主动净成交方向与 V15 一致。信号确认 5 分钟后按开盘价计算。',
        '1R 取已收盘小时 ATR14 与收盘价之比，限制在 0.5% 至 2%。止损 1R，止盈 2R，最迟信号后 4 小时退出。',
        '常规每边手续费 5 基点、滑点 2 基点。压力每边 10 和 5 基点。计入跨越的资金费。延迟指信号后 10 分钟进场。',
        '全期含选型历史。末段锁定 31 笔中，最赚钱的三笔合计占净额约 80%。币安重训、OKX 和主样本使用同段 BTC 行情。',
        '先看「每日净额」和「末段成交」，再用「原始信号」查漏单原因。「同点退出」统一预留 4 小时，单独比较离场方式。',
        '时间列采用北京时间，分段按 UTC 五分钟线开盘日。止盈止损的时间为触发 K 线起点。所有价格均为扣费及滑点前的参考价。']):
        band(ws,20+j,9,msg,'EFF6FA',INK,10)
    d = read('daily')
    d['a'] = d.candidate.cumsum()
    d['b'] = d.base.cumsum()
    daily = [[r.date_utc,r.candidate,r.base,r.difference,r.a,r.b,r.a-r.b] for r in d.itertuples()]
    ws = table('每日净额','01    /    末 30 天 · 逐日对照','日期为 UTC 信号 K 线开盘日。按信号归属盈亏，含没有成交的日期。差额为锁定减去不加过滤。单位 USDT。',
        ['信号日','锁定当日','对照当日','当日差额','锁定累计','对照累计','累计差额'],[20]+[17]*6,daily,[None]+[CASH]*6,tint=TEAL)
    chart = LineChart()
    chart.title = '末段累计净额  ·  USDT'
    chart.width,chart.height = 21,11
    chart.add_data(Reference(ws,min_row=4,max_row=34,min_col=5,max_col=6),titles_from_data=True)
    chart.set_categories(Reference(ws,min_col=1,min_row=5,max_row=34))
    chart.x_axis.tickLblPos='low'
    chart.x_axis.tickLblSkip=6
    chart.legend.position='b'
    for series,colour in zip(chart.series,(TEAL,BLUE)):
        series.graphicalProperties.line.solidFill = colour
        series.smooth = False
    ws.add_chart(chart,'I5')
    ws.print_area = 'A1:U34'

def logs():
    f = read('full-signals')
    end = read('bn-signals')
    for title,frame in [('末段成交',end),('全期成交',f),('补充成交',read('post'))]:
        rows = []
        for r in frame[frame.status=='trade'].itertuples():
            rows.append([stamp(r.t),DIRECTION[r.side],r.volume_ratio,r.signed_flow,stamp(r.entry_t),r.entry,
                         r.risk,r.entry*(1-r.side*r.risk),r.entry*(1+2*r.side*r.risk),
                         stamp(r.exit_t),r.exit,OUT[r.why],r.gross/10,r.cost/10,r.funding/10,r.net/10,r.stress/10])
        table(title,'02    /    '+title+'   ·   币安 V15 单仓模拟',
              '2026 年北京时间。退出时刻为到期时刻或触发所在 5 分钟线的起点。主动量乘以交易方向，正数表示同向。费用为双边手续费与滑点，资金费带符号。盈亏单位 USDT。',
              ['信号时刻','方向','成交量倍数','主动量占比','入场时刻','入场价','止损距离','止损价','止盈价',
               '退出时刻','退出价','原因','毛盈亏','费用','资金费','净盈亏','压力净额'],
              [20,9,15,15,20,15,14,15,15,20,15,10,13,12,14,14,14],rows,
              [TIME,None,'0.000',PCT,TIME,CASH,PCT,CASH,CASH,TIME,CASH,None,CASH,CASH,'0.0000',CASH,CASH],
              freeze='C5',tint=TEAL)
    records = []
    for r in f.itertuples():
        if r.status=='trade':
            why = '成交'
        elif r.status=='occupied':
            why = '已有持仓'
        else:
            why = '、'.join(k for k,skip in [('量不足',not r.signal_volume),('主动量不同向',not r.signal_flow)] if skip)
        records.append([stamp(r.t),PHASE['fit' if r.day<30 else 'fold_1' if r.day<45 else 'fold_2' if r.day<60 else 'test'],
                        DIRECTION[r.side],why,r.volume_ratio,r.signed_flow,r.risk,r.net/10 if why=='成交' else None,
                        '是' if r.v21_short_active else '否',r.i])
    raw = inputs(90)[0]
    for s in raw[~raw.i.isin(f.i)].itertuples():
        records.append([stamp(ORIGIN+(s.i+1)*STEP),'末 30 天',DIRECTION[s.side],'不足四小时',None,None,None,None,None,s.i])
    assert len(records)==993 and sum(r[3]=='成交' for r in records)==86
    table('原始信号','03    /    币安 V15 原始 993 次触发    ·    按全期连续回放标记',
        '信号采用北京时间。只列实际模拟成交的净额，单位 USDT。阶段按 UTC 开盘日分组，全期连续持仓，不在选型段边界重置。最后两次缺少完整 4 小时。',
        ['信号时刻','所处阶段','方向','处理结果','成交量倍数','同向净量占比','止损距离','净盈亏','V21 有效空单','原始行号'],
        [20,16,9,31,15,17,14,14,17,14],records,[TIME,None,None,None,'0.000',PCT,PCT,CASH,None,'0'],freeze='C5')


def comparisons():
    rows = []
    for r in read('paired').itertuples():
        rows.append([PHASE[r.period],MODES[r.mode],r.n,r.win_pct/100,r.payoff,r.total,r.stress,r.drawdown,r.loss_run])
    table('同点退出','04    /    只换退出规则    ·    事后归因',
          '所有方式统一保留 4 小时时间，提前平仓也不重新入场。末段 28 个入场点，全期 76 个。金额单位 USDT。该组成交数与主检验不同。',
          ['时段','退出方式','成交数','净胜率','盈亏比','累计净额','压力净额','最大回撤','最长连亏'],
          [16,26,12,14,13,16,16,16,13],rows,[None,None,'0',PCT,CASH,CASH,CASH,CASH,'0'],focus=(3,8))
    rows = []
    for r in read('paired-test').itertuples():
        rows.append([stamp(r.entry_t),DIRECTION[r.side],r.entry,r.risk,r.m30,r.m60,r.h4,r.bracket,r.trail,r.bracket-r.trail])
    table('同点明细','05    /    末段相同入场点    ·    逐笔净盈亏',
          '北京时间，每笔 1,000 USDT。最后一列为固定止盈止损减去移动止损，正值表示固定方式净额更高。每个入场点均预留 4 小时。',
          ['入场时刻','方向','入场价','止损距离','30 分钟','60 分钟','4 小时','固定止盈止损','移动止损','固定减移动'],
          [20,10,16,13,14,14,14,18,14,16],rows,[TIME,None,CASH,PCT]+[CASH]*6,freeze='C5')
    rank = pd.read_csv(HERE/'freeze/ranking.csv')
    v = read('diagnostics')
    d = rank.merge(v[v.source=='bn'],on=['mode','rule'],validate='1:1',suffixes=('_select',''))
    d = d.sort_values(['enough','weaker','total_select','rule','mode'],ascending=[False,False,False,True,True])
    rows = []
    for r in d.itertuples():
        lock = r.rule=='flow_volume' and r.mode=='bracket'
        flag = '已锁定' if lock else '两段均正' if r.eligible else '未入选' if r.enough else '笔数不足'
        rows.append([RULES[r.rule],MODES[r.mode],flag,r.n1,r.total1,r.n2,r.total2,r.n,r.win_pct/100,
                     r.payoff,r.total,r.stress,r.drawdown,r.loss_run])
    assert len(rows)==120 and rows[0][2]=='已锁定'
    table('全部组合','06    /    24 种入场条件 × 5 种退出方式    ·    按选型规则排序',
          '只在两段选型期各有至少 8 笔、合计至少 24 笔的组合中，优先选择较弱期净额最高者。末段结果只供复盘。零成交时胜率和回撤留空。金额单位 USDT。',
          ['入场过滤','退出方式','选型状态','一期笔数','一期净额','二期笔数','二期净额','末段笔数','末段胜率','末段盈亏比','末段净额','末段压力','末段回撤','末段连亏'],
          [30,25,15,13,14,13,14,13,14,15,14,14,14,13],rows,
          [None,None,None,'0',CASH,'0',CASH,'0',PCT,CASH,CASH,CASH,CASH,'0'],freeze='C5',focus=(0,))
    conditions = ['选型合格','末段至少 30 笔','末段前半盈利','末段后半盈利','剔除最佳信号日仍盈利',
                  '日均净额区间下界大于零','日均增量区间下界大于零','压力成本仍盈利','延迟入场仍盈利',
                  '币安重训至少 10 笔','币安重训盈利','OKX 至少 10 笔','OKX 盈利']
    rows = [[j,desc,r.condition,'通过' if r.passed else '未通过']
            for j,(desc,r) in enumerate(zip(conditions,read('checks').itertuples(),strict=True),1)]
    table('判定','07    /    13 项事前条件    ·    须全部通过',
          '两项区间采用连续 3 天循环块重抽 10,000 次，包含空仓日。区间见「结论」。',
          ['序号','判定条件','核对字段','结果'],[12,43,32,17],rows,['0',None,None,None])


def export(path):
    overview()
    logs()
    comparisons()
    data = BytesIO()
    wb.save(data)
    # Stabilize writer metadata and ZIP entry times so the artifact can be reproduced.
    with ZipFile(data) as src,ZipFile(path,'x',compression=ZIP_DEFLATED) as dest:
        for z in src.infolist():
            body = src.read(z)
            if z.filename=='docProps/core.xml':
                body = re.sub(rb'(<dcterms:modified[^>]*>)[^<]+',rb'\g<1>2026-12-19T00:00:00Z',body)
            z.date_time=(2026,12,19,0,0,0)
            dest.writestr(z,body)
    check = load_workbook(path,data_only=True)
    assert len(check.sheetnames)==10
    assert check['原始信号'].max_row==997 and check['全部组合'].max_row==124
    assert len(check['每日净额']._charts)==1
    for tab,cell,n in [('末段成交','F5',31),('全期成交','F10',86),('补充成交','F12',4)]:
        ws = check[tab]
        assert ws.max_row==n+4
        assert abs(sum(c.value for c in ws['P'][4:])-check['结论'][cell].value)<1e-7
    assert abs(check['每日净额']['E34'].value-check['结论']['F5'].value)<1e-7
    assert abs(sum(c.value for c in check['同点明细']['H'][4:])-check['同点退出']['F8'].value)<1e-7
    print(path,'verified',check.sheetnames)
    check.close()


if __name__=='__main__':
    export(Path(sys.argv[1]))
