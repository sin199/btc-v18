"""Portable, offline tables for comparing frozen RF01 and RF02 calls."""
from pathlib import Path
from datetime import datetime
import pandas as pd
import xlsxwriter
from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
FILE = HERE/'V23-receipts.xlsx'
LATE = HERE/'refresh'/'out'


def table(book, sheet, title, subtitle, headers, widths, values, types, freeze=1):
    ws = book.add_worksheet(sheet)
    ws.hide_gridlines(2)
    ws.set_tab_color('#12796B')
    ws.set_zoom(88)
    ws.freeze_panes(4,freeze)
    ws.set_row(0,32)
    ws.set_row(1,29)
    ws.set_row(2,6)
    ws.set_row(3,28)
    for i,w in enumerate(widths):
        ws.set_column(i,i,w)
    font = dict(font_name='Microsoft YaHei', valign='vcenter')
    def fmt(**args):
        return book.add_format({**font,**args})
    ws.merge_range(0,0,0,len(widths)-1,title,fmt(bold=True,font_size=16,
                   bg_color='#12334B',font_color='#FFFFFF',indent=1))
    ws.merge_range(1,0,1,len(widths)-1,subtitle,fmt(font_size=10,
                   bg_color='#E5F4F0',font_color='#15564F',indent=1))
    ws.write_row(3,0,headers,fmt(bold=True,font_size=10,bg_color='#176C67',
                                  font_color='#FFFFFF',align='center'))
    styles = {}
    for k in set(types):
        num = {'p':'0.00%', 'd':'+0.00%;[Red]-0.00%;0.00%', 'b':'+0.00;[Red]-0.00;0.00',
               'n':'#,##0', 'm':'0.0', 't':'yyyy-mm-dd hh:mm', 'v':'#,##0.00'}
        for stripe, bg in enumerate(['#FFFFFF','#F0F5F8']):
            styles[k,stripe] = fmt(bg_color=bg,font_color='#17354C',align='center',
                                    num_format=num.get(k,'General'),font_size=10)
    for j, row in enumerate(values,4):
        assert len(row)==len(headers)==len(types)==len(widths)
        ws.set_row(j,22)
        for i,x in enumerate(row):
            ws.write(j,i,None if pd.isna(x) else x,styles[types[i],j%2])
    ws.autofilter(3,0,len(values)+3,len(widths)-1)
    ws.set_landscape()
    ws.fit_to_pages(1,0)
    ws.repeat_rows(0,3)


def read(label, late=False):
    return pd.read_csv((LATE if late else HERE/'results')/(label+'.csv'))


def build():
    if FILE.exists():
        raise FileExistsError(FILE)
    a,b = read('summary'), read('summary',True)
    a = a[a.lag.isin([3,6])].rename(columns={'group':'model'})
    names = dict(A='原方向', F='首分钟买卖压力', P='仅价格等特征', S='仅强度',
                 R='五分钟复判', K='五分钟同向才保留', D='新 D1',
                 H='一小时反向', C='新 C1 符号', U='恒多', B='恒空')
    side = {1:'多',-1:'空',0:'全部'}
    q = pd.concat([a,b],ignore_index=True)
    with xlsxwriter.Workbook(FILE, {'strings_to_urls':False,'strings_to_formulas':False}) as book:
        book.set_properties({'title':'V23 到达后的方向复核','author':'BTC Research',
                             'created':datetime(2026,12,30)})
        vals = []
        for r in q[q.n>0].sort_values(['side','lag','model'],key=lambda x:x.abs()
                                        if x.name=='side' else x,kind='stable').itertuples():
            vals.append([names[r.model],r.lag,side[r.side],r.hits,r.n,r.accuracy,r.n/24,
                         r.first_hits,r.early_hits,r.caught,r.missed,r.net14,r.net30])
        table(book,'方向对照','V23  /  币安 BTCUSDT 永续  ·  提醒到达后 30 分钟',
            '2024.12 – 2026.11  |  模拟历史  ·  T 为信号收盘  ·  同延迟对照原方向  ·  首触为 ±0.20%  ·  净值含资金费与两档假设往返成本',
            ['方法','T 后分钟','方向','判对','提醒','准确率','月均','首触对','提前且对','报到波段','漏报波段','净 14 bp','净 30 bp'],
            [25,14,11,11,11,14,11,11,13,14,14,14,14],vals,'xsxnnp mnnnnbb'.replace(' ',''),2)
        changes = read('paired',True)
        vals = [[r.lag,side[r.original],r.n,r.changed,r.fixed,r.broken,r.new-r.old,r.delta,r.low,r.high]
                for r in changes.itertuples()]
        table(book,'改向复盘','五分钟更新  /  原方向的得失',
            '只改一次  ·  原方向分组  ·  每个时刻只算一条  ·  置信区间按连续 7 天循环抽样 10,000 次计算',
            ['T 后分钟','原方向','提醒','改向','改对','改错','净改对','命中率差','95% 下界','95% 上界'],
            [15,14,12,12,12,12,13,15,15,15],vals,'nxnnnnnddd')
        left = read('month').query('lag==3')
        both = read('monthly',True).query('lag==7')
        vals = []
        for r in both.itertuples():
            m = left[left.month==r.month].set_index('group')
            f = m.loc['F']
            vals.append([r.month,r.n,m.loc['A'].hits/r.n,f.n,f.hits/f.n,f.longs,
                         f.long_hits,f.shorts,f.short_hits,r.changed,r.fixed,r.broken,r.A/r.n,r.R/r.n])
        table(book,'逐月','24 个月  /  同一批候选的两次检验',
              'F 只筛选  ·  R 只改向  ·  3 分钟与 7 分钟分别从各自到达时刻起算 30 分钟',
              ['月份','候选','原 3 分','F 提醒','F 3 分','F 多','多判对','F 空','空判对','R 改向','改对','改错','原 7 分','R 7 分'],
              [15,12,13,12,13,11,12,11,12,12,11,11,13,13],vals,'xnpnpnnnnnnnpp')
        d = read('decisions').set_index('t')
        c = read('calls',True).set_index('t')
        fast = read('paths').query('lag==3').set_index('t')
        slow = read('paths_long',True).query('lag==7').set_index('t')
        vals = []
        def move(v):
            return {1:'涨',-1:'跌',0:'平或缺失'}[v]
        for t, row in d.iterrows():
            u = c.loc[t]
            f,g = fast.loc[t],slow.loc[t]
            direction = side[row.side]
            flip = '保持'
            if u.R != row.side:
                flip = '改对' if u.R==g.actual else ('改错' if g.actual==row.side else '无变化')
            vals.append([pd.Timestamp(t,unit='ms').to_pydatetime(),direction,
                         '保留' if row.F else '跳过',f.entry/100,f.exit/100,move(f.actual),
                         '对' if row.side==f.actual else '错',side[u.g5] if u.g5 else '无',
                         side[u.R],g.entry/100,g.exit/100,move(g.actual),flip])
        table(book,'逐条','4,042 条候选  /  价格单位 USDT',
              '时间为 UTC  ·  价格取分钟边界后 10 秒内首笔  ·  对错列按原方向  ·  筛选末列查看改错或改对的记录',
              ['收盘 T (UTC)','原方向','F','3 分到达','再过 30 分','涨跌','原判定','5 分 G2','R','7 分到达','再过 30 分','涨跌','改向结果'],
              [24,13,12,16,16,11,12,13,10,16,16,11,14],vals,'txxvvxxxxvvxx',2)
    book = load_workbook(FILE,read_only=True,data_only=True)
    assert [s.max_row-4 for s in book.worksheets] == [68,6,24,4042]
    rows = list(book['逐条'].iter_rows(min_row=5,values_only=True))
    assert sum(r[-1]=='改对' for r in rows)==42 and sum(r[-1]=='改错' for r in rows)==52
    assert sum(r[2]=='保留' for r in rows)==1217
    assert sum(r[2]=='保留' and r[6]=='对' for r in rows)==661
    assert sum(r[6]=='对' for r in rows)==2248
    book.close()


if __name__ == '__main__':
    build()
