"""Static Chinese LC03 review workbook. Usage: python -B workbook.py out V23-LC03.xlsx"""
from pathlib import Path
from datetime import datetime
import sys

import pandas as pd
import xlsxwriter
from openpyxl import load_workbook


def check(ok, label):
    if not ok:
        raise ValueError(label)


def create(folder, dest):
    if dest.exists():
        raise FileExistsError(dest)
    def read(key):
        return pd.read_csv(folder/(key+'.csv'), float_precision='round_trip')
    totals = read('summary').set_index(['model','lag','side']).sort_index()
    calls = read('calls').set_index('t')
    paths = read('paths').set_index(['t','model','lag']).sort_index()
    month = read('month').set_index(['month','model','lag']).sort_index()
    check(len(calls) == 614 and calls.index.is_unique and calls.index.is_monotonic_increasing,
          'locked calendar')
    methods = [('X 原发','X',2), ('X 晚发','X',3), ('Y 加首分','Y',3), ('B 收盘','B',3)]
    sides = {1:'多', -1:'空'}
    def pair(m, d, sign=0):
        return totals.loc[m,d,sign], totals.loc[m,d+3,sign]
    expected = {}
    with xlsxwriter.Workbook(dest, {'strings_to_formulas':False, 'strings_to_urls':False,
                                    'in_memory':True}) as book:
        book.set_properties(dict(author='BTC Research', title='V23 LC03 等待一分钟后的开仓方向',
                                 created=datetime(2026,12,30)))
        def fmt(bg, fg, bold=False, size=10, align='center', form='General'):
            return book.add_format(dict(font_name='Microsoft YaHei', font_size=size, bold=bold,
                bg_color=bg, font_color=fg, align=align, valign='vcenter', num_format=form))
        title = fmt('#132E48', '#FFFFFF', True, 13)
        note = fmt('#DEF2EF', '#124A48', False, 10)
        head = fmt('#116663', '#FFFFFF', True)
        formats = {'p':'0.00%','s':'+0;-0;0','b':'+0.00;-0.00;0.00','t':'yyyy-mm-dd hh:mm'}
        styles = {(k,i):fmt(bg, '#17344F', form=form)
                  for k,form in {**formats,'':'General'}.items()
                  for i,bg in enumerate(['#FFFFFF','#EDF4F8'])}
        good = fmt('#DBF3EC','#076455',True)
        bad = fmt('#FDE8E3','#9B3221',True)
        def tab(name, widths, freeze):
            nonlocal ws, width, rows
            ws = book.add_worksheet(name)
            width = len(widths)
            rows = expected[name] = []
            ws.hide_gridlines(2)
            ws.set_zoom(90)
            ws.set_tab_color('#116663')
            ws.freeze_panes(*freeze)
            ws.set_landscape()
            ws.fit_to_pages(1,0)
            for i,w in enumerate(widths):
                ws.set_column(i,i,w)
        def banner(text, style=note):
            k = len(rows)
            ws.set_row(k, 29 if style is title else 22)
            ws.merge_range(k,0,k,width-1,text,style)
            rows.append([text]+[None]*(width-1))
        def row(values, kinds='', header=False):
            k = len(rows)
            check(len(values)==width,'column count')
            rows.append(values)
            ws.set_row(k, 24 if header else 21)
            for j,v in enumerate(values):
                kind = kinds[j] if j<len(kinds) else ' '
                style = head if header else styles[kind.strip(),k%2]
                if v in ('对','错'):
                    style = good if v=='对' else bad
                ws.write(k,j,v,style)
        def header(line):
            row(line.split(), header=True)
        def filtered():
            ws.autofilter(2,0,len(rows)-1,width-1)
            ws.repeat_rows(0,2)
        ws, width, rows = None, 0, []
        tab('概览',[16,11,11,11],(2,0))
        banner('V23 LC03   /   晚发一分钟',title)
        banner('BTCUSDT 永续  ·  614 次历史模拟')
        banner('2024.12 至 2026.11  ·  月均 25.58 次')
        banner('Y 两档均低于 70%，维持原判向基线')
        header('方向正确率 到达分钟 快档 慢档')
        pairs = []
        for label,m,d in methods:
            a,b = pair(m,d)
            pairs.append((a.hits,b.hits))
            row([label,f'{d} / {d+3}',a.hits/a.n,b.hits/b.n],'  pp')
        banner('分钟从收盘起算，到达后 30 分钟判方向')
        banner('原发在收盘时发，其余均等一分钟再发')
        banner('B 只看收盘前，Y 另看首分钟反应')
        header('判对条数 快档 慢档 都对')
        for label,m,d in methods:
            a,b = pair(m,d)
            row([label,a.hits,b.hits,a.both])
        header('净增条数 对照 快档 慢档')
        for label,base,i,j in [('只等一分钟','晚−原',1,0),('同钟改模型','Y−晚',2,1),
                               ('合并影响','Y−原',2,0),('首分钟信息','Y−B',2,3)]:
            row([label,base,pairs[i][0]-pairs[j][0],pairs[i][1]-pairs[j][1]],'  ss')
        banner('晚、原分别指 X 晚发与 X 原发')
        header('净均值bp 快档 慢档 双严格')
        for label,m,d in methods:
            a,b = pair(m,d)
            row([label,a.net14,b.net14,a.joint],' bb')
        banner('含资金费与双边合计 14 bp 模拟成本')
        banner('双严格为两档均满足提前要求的条数')
        banner('收盘至送达未触 ±0.20%，之后同向先触')
        banner('须确认至少提前 300 秒且半小时末价对')

        tab('分多空',[16,10,11,12,12,14,14,13,13,13,14,14],(3,2))
        banner('开仓方向   /   按每种方法实际判断的多空分别统计',title)
        banner('X 原发在收盘后 2、5 分钟收到，其余为 3、6 分钟  ·  净均值含资金费与双边合计 14 bp')
        header('方法 方向 次数 快档对 慢档对 快档率 慢档率 两档都对 两档严格 严格率 快净bp 慢净bp')
        for label,m,d in methods:
            for s in (1,-1):
                a,b = pair(m,d,s)
                row([label,sides[s],a.n,a.hits,b.hits,a.hits/a.n,b.hits/b.n,a.both,
                     a.joint,a.joint/a.n,a.net14,b.net14],'     pp  pbb')
        filtered()
        tab('逐月',[15,10,10,10,14,14,13,13,13,13,13,13,13],(3,1))
        banner('24 个月   /   首分钟模型 Y 与原方向 X',title)
        banner('按收盘所属 UTC 月归组  ·  多空为 Y 次数  ·  X 原发和晚发列均为判对条数  ·  净均值按双边合计 14 bp')
        header('UTC月份 次数 多 空 Y快档率 Y慢档率 X原快对 X原慢对 X晚快对 X晚慢对 Y双严格 Y快净bp Y慢净bp')
        for key in sorted(month.index.get_level_values(0).unique()):
            a,b = month.loc[key,'Y',3], month.loc[key,'Y',6]
            row([key,a.n,a.longs,a.shorts,a.hits/a.n,b.hits/b.n,
                 *[month.loc[(key,'X',d),'hits'] for d in (2,5,3,6)],
                 a.joint,a.net14,b.net14],'    pp     bb')
        check(len(rows)==27,'24 months')
        filtered()
        tab('逐条',[23,10,10,12,12,12,12,12,12,12,13,13,13,13,13,13],(3,1))
        banner('614 次收盘   /   按北京时间查找，筛选第四列查看改判',title)
        banner('X 原发为收盘后 2、5 分钟，X 晚发和 Y 为 3、6 分钟  ·  对错按到达后半小时涨跌判定，平价计错  ·  净值含资金费及双边 14 bp')
        header('收盘北京时间 X方向 Y方向 是否改判 X原快 X原慢 X晚快 X晚慢 Y快 Y慢 Y快严格 Y慢严格 Y快净bp Y慢净bp B方向 原五法')
        for t,r in calls.iterrows():
            legs = [paths.loc[(t,m,d)] for m,d in [('X',2),('X',5),('X',3),('X',6),('Y',3),('Y',6)]]
            check(all(z.side==r.X for z in legs[:4]) and all(z.side==r.Y for z in legs[4:]),
                  'locked sides')
            dt = pd.Timestamp(t,unit='ms',tz='UTC').tz_convert('Asia/Shanghai').tz_localize(None)
            row([dt.to_pydatetime(),sides[r.X],sides[r.Y],'改判' if r.X!=r.Y else '同向',
                 *['对' if z.hit else '错' for z in legs],
                 *['通过' if z.strict else '未过' for z in legs[4:]],
                 legs[4].net14,legs[5].net14,sides[r.B],'一致' if r.agree else '分歧'],'t           bb')
        filtered()
        for j,(m,d) in enumerate([('X',2),('X',5),('X',3),('X',6),('Y',3),('Y',6)]):
            check(sum(r[4+j]=='对' for r in rows[3:])==totals.loc[(m,d,0),'hits'], 'path totals')
    check_book = load_workbook(dest, read_only=True, data_only=False)
    try:
        check(check_book.sheetnames==list(expected),'sheets')
        check(check_book.properties.creator=='BTC Research','author')
        for name, table in expected.items():
            for actual, reference in zip(check_book[name].rows, table, strict=True):
                for cell, value in zip(actual,reference,strict=True):
                    check(cell.data_type!='f','formula')
                    v = cell.value
                    check(v==value or (isinstance(v,(float,int)) and abs(v-value)<1e-10),
                          (name,v,value))
    finally:
        check_book.close()
    print('LC03 workbook verified:', {k:len(v) for k,v in expected.items()})


if __name__=='__main__':
    create(*map(Path,sys.argv[1:]))
