"""Create a static mobile-friendly XLSX and verify every table, type and total on readback."""
from datetime import datetime
from pathlib import Path
import json
import math
import sys
from zipfile import ZipFile

import pandas as pd
import openpyxl
import xlsxwriter
from spot.tables import ALT, HERE, all_frames

DARK = '#102C40'
INK = '#173650'
SUB = '#415D70'
TEAL = '#046F69'
WARM = '#944618'
SOFT = '#EDF5F5'
RULE = '#DDE9EA'


def width(label):
    if label=='方法':
        return 23
    if '时刻' in label:
        return 24
    if any(z in label for z in ['价格','起价','终价','日期','净基点','间隔','差','其余','分母']):
        return max(16,2*len(label)+2)
    return max(12,2*len(label)+1)


def field(name):
    if name.endswith('率'):
        return 'percent'
    if name.endswith('BTC'):
        return 'volume'
    if name.endswith(('基点','起价','终价','USDT')) or name=='月均发出':
        return 'number'
    return 'plain'


def notes(wb,formats,summary):
    v = json.loads((ALT/'verdict.json').read_text())
    a = summary[summary['方法']=='分歧保留空向 F'].iloc[0]
    s = wb.add_worksheet('先读')
    s.set_tab_color(TEAL)
    s.hide_gridlines(2)
    s.set_column(0,0,17)
    s.set_column(1,6,12)
    s.merge_range(0,0,0,6,'BTCUSDT 永续   /   送达后方向复核',formats['title'])
    s.set_row(0,38)
    s.merge_range(1,0,1,6,'币安公开历史归档    ·    2024 年 12 月 — 2026 年 11 月    ·    UTC',formats['sub'])
    s.set_row(1,26)
    text = [
        ('研究目标','收到后 30 分钟方向准确率达到 70%，同时月均至少 20 条。结算时机由使用者决定。全表只作历史模拟。'),
        ('原时钟','每小时整点或半点。笔数筛选留下 492 条，主档 280 条正确。同一名单上，原方向判对 283 条，只用永续量价判对 286 条。'),
        ('另换时点',f'每小时第 15 和 45 分钟。原方向看空而笔数改多时保留空向，条件 F 共 {v["count"]} 条，180 秒判对 {int(a["主档判对"])} 条，360 秒判对 {int(a["慢档判对"])} 条。'),
        ('方向代号','G 是原时钟模型。A 加入永续价量，B 再加撮合笔数和数量的差异。X 另用现货价量。F 是选时条件，保留 G 的空向。'),
        ('同名单','B 的分数与过去 120 天比较，保留达到历史筛选线的时点。三行的发报时刻完全相同，方便拆开择时与判向。'),
        ('时间与报价','T 是原始基准时刻。起算秒是相对 T 的等待。取两端各 10 秒内的首笔公开成交，相隔 30 分钟。上涨对应多，下跌对应空。平价和缺失均不算对。'),
        ('成本','价格单位为 USDT。两端交易成本各 7 基点，压力情景各 15 基点，并计跨结算资金费。1 基点等于 0.01%。方向正确也可能不足以覆盖成本。'),
        ('严格提前','送达前未触及相对前收的上下 20 基点。送达后首次触及在第 5 分钟到第 30 分钟前，方向唯一，且终点仍与提醒同向。'),
        ('漏报','以 5 分钟间距扫描行情，独立去重得到 10,314 个波段。统计先于波段 5 至 30 分钟的提醒。未发提醒计漏报，不计方向判对。'),
        ('如何复核','在整半点表筛选 B 入选，逐行比较 G、A、B。在换时点表筛选 F 入选，查看 G 对错。事后间隔 ≥60 分钟的标记只用于检查窗口重叠。'),
        ('局限','同一市场的历史检验重复使用，换时点未引入新的市场区间。交易所时间不能证明实际通知延迟。只读历史数据，没有真实成交或部署。'),
    ]
    for i,(k,t) in enumerate(text,3):
        s.set_row(i,48 if i not in (4,5,8) else 57)
        s.write(i,0,k,formats['key'])
        s.merge_range(i,1,i,6,t,formats['body'])
    s.fit_to_pages(1,1)
    s.set_paper(9)
    s.freeze_panes(2,0)


def generate(target):
    frames = all_frames()
    assert not target.exists()
    with xlsxwriter.Workbook(str(target),{'strings_to_urls':False,'strings_to_formulas':False}) as wb:
        wb.set_properties({'title':'BTC 永续模拟研究与方向复核','author':'BTC Research',
                           'created':datetime(2026,12,26)})
        def style(bg, fg, size=11, bold=False, **other):
            return wb.add_format(dict(bg_color=bg,font_color=fg,font_size=size,bold=bold,
                                     font_name='Microsoft YaHei',valign='vcenter',**other))
        formats = {'title':style(DARK,'#FFFFFF',16,True,indent=1),
                   'sub':style(SOFT,INK,10,indent=1),
                   'head':style(TEAL,'#FFFFFF',10,True,align='center'),
                   'key':style(SOFT,TEAL,11,True,align='center',bottom=1,bottom_color=RULE),
                   'body':style('#FFFFFF',INK,11,text_wrap=True,indent=1,bottom=1,bottom_color=RULE)}
        for idx,bg in enumerate(['#FFFFFF','#F2F7FA','#E1F3ED','#FFF0E3']):
            for kind,fmt in [('plain','General'),('percent','0.00%'),('number','#,##0.00'),('volume','#,##0.000')]:
                formats[kind,idx] = style(bg,TEAL if idx==2 else WARM if idx==3 else INK,10,
                                          idx>=2,align='center',num_format=fmt)
        notes(wb,formats,frames[0][3])
        for num,(name,title,subtitle,table) in enumerate(frames,1):
            sh = wb.add_worksheet(name)
            sh.hide_gridlines(2)
            sh.set_tab_color(TEAL if num<3 else SUB)
            sh.set_landscape()
            sh.set_paper(9)
            sh.fit_to_pages(1,0)
            sh.repeat_rows(0,3)
            sh.set_zoom(90)
            sh.set_row(0,34)
            sh.set_row(1,24)
            sh.set_row(2,5)
            sh.set_row(3,25)
            sh.merge_range(0,0,0,len(table.columns)-1,f'0{num}    /    '+title,formats['title'])
            sh.merge_range(1,0,1,len(table.columns)-1,subtitle,formats['sub'])
            sh.freeze_panes(4,1)
            for j,head in enumerate(table.columns):
                sh.set_column(j,j,width(head)+2.5)
                sh.write(3,j,head,formats['head'])
            for i,row in enumerate(table.itertuples(index=False,name=None),4):
                sh.set_row(i,21)
                for j,(k,value) in enumerate(zip(table.columns,row,strict=True)):
                    accent = i%2
                    if k.endswith('对错') or k.endswith('入选'):
                        if value in ['是','对']:
                            accent = 2
                        elif value=='错':
                            accent = 3
                    if k=='方法' and value in ['同名单 B','分歧保留空向 F']:
                        accent = 2
                    if pd.isna(value):
                        value = None
                    sh.write(i,j,value,formats[field(k),accent])
            sh.autofilter(3,0,3+len(table),len(table.columns)-1)
    verify(target)


def verify(target):
    frames = all_frames()
    with ZipFile(target) as z:
        assert not any('externalLinks' in k or k.endswith('.bin') for k in z.namelist())
        assert z.testzip() is None
    book = openpyxl.load_workbook(target,read_only=True)
    assert book.sheetnames == ['先读']+[f[0] for f in frames]
    cells = 0
    for title,_,_,table in frames:
        page = book[title]
        rows = page.iter_rows(min_row=4)
        assert [x.value for x in next(rows)]==list(table)
        for left,right in zip(rows,table.itertuples(index=False,name=None),strict=True):
            for cell,original in zip(left,right,strict=True):
                cells += 1
                assert cell.data_type not in ('f','e')
                if pd.isna(original):
                    assert cell.value is None
                elif isinstance(original,str):
                    assert cell.value==original
                else:
                    assert math.isclose(cell.value,original,rel_tol=1.e-10,abs_tol=1.e-9)
    # Count the visible classifications directly, without using the saved rates.
    for sheet,gate,model,source,d1 in [('整半点','B 入选','B','同名单 B',180),
                                       ('整半点','B 入选','A','同名单 A',180),
                                       ('整半点','B 入选','G','同名单 G',180),
                                       ('换时点','F 入选','G','分歧保留空向 F',180),
                                       ('现货增量','X 入选','X','筛选后 X',150)]:
        rowset = book[sheet].iter_rows(min_row=4,values_only=True)
        frame = pd.DataFrame(rowset,columns=next(rowset))
        selected = frame[frame[gate]=='是']
        line = frames[0][3].set_index('方法').loc[source]
        assert len(selected)==line['分母']
        for d,key in [(d1,'主档判对'),(d1+180,'慢档判对')]:
            assert (selected[f'{d}秒 {model} 对错']=='对').sum()==line[key]
    book.close()
    print(len(frames)+1,'sheets',cells,'data cells checked')


if __name__=='__main__':
    {'build':generate,'check':verify}[sys.argv[1]](Path(sys.argv[2]))
