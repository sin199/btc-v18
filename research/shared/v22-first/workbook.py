"""Mandarin review workbook. Activity rows are simulated signals, never messages or fills."""
import csv
import gzip
from datetime import datetime,timezone,timedelta
from pathlib import Path
import sys
import xlsxwriter
from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
V = {'bn':'币安','okx':'OKX'}
SIDE = {'0':'全部','1':'多','-1':'空'}
RULE = {'three':'新判断','D1_same':'原方向同刻','price_same':'仅价格同刻','alert':'原预警',
        'single':'新判断去重叠','D1':'原方向全时','flow':'成交量全时','price':'价格全时'}
CASE = {'main':'主检验','far':'距离 0.3%','near':'距离 0.1%','instant':'立即观察',
        'later':'等 5 分钟','quick':'看 5 分钟','longer':'看 30 分钟'}


def records(name):
    with (HERE/name).open() as f:
        yield from csv.DictReader(f)


def items(method):
    for k in V:
        with gzip.open(HERE/f'results/{k}.csv.gz','rt') as f:
            for r in csv.DictReader(f):
                if r[method] not in ('1','-1'):
                    continue
                utc = datetime.fromtimestamp(int(r['T'])/1000,timezone.utc)
                cn = (utc+timedelta(hours=8)).strftime('%Y-%m-%d %H:%M')
                s,y = r[method],r['y']
                verdict = {'2':'先后不明','0':'未走够'}.get(y,'先走对' if y==s else '先走反')
                yield [V[k],cn,'近期' if int(r['i'])>=275*288 else '早期',SIDE[s],float(r['anchor']),
                       verdict,int(r['minute']) or None,
                       {'0':'未触及','1':'上','-1':'下','2':'不明'}[y],SIDE[r['D1']],
                       float(r['down_before' if s=='1' else 'up_before'])/10000]


def build(path):
    book = xlsxwriter.Workbook(path)
    book.set_properties({'title':'V22 · 先走哪边','created':datetime(2026,12,18)})
    def fmt(**x):
        return book.add_format(dict({'font_name':'Microsoft YaHei','font_color':'#133348',
                                     'font_size':10,'valign':'vcenter'},**x))
    title = fmt(bold=True,font_size=17,font_color='white',bg_color='#142D47',indent=1)
    header = fmt(bold=True,font_color='white',bg_color='#344D69',align='center')
    note = fmt(text_wrap=True,bg_color='#E8F3F7',indent=1)
    band = fmt(font_color='white',bold=True,bg_color='#11685F',indent=1)
    data = {(i,typ):fmt(align='center',num_format=mask,bg_color=bg)
            for i,bg in enumerate(['#F2F5F8','#FFFFFF'])
            for typ,mask in [('s','General'),('n','#,##0'),('p','0.00%'),('d','#,##0.0')]}
    green = fmt(bold=True,font_color='#096451',bg_color='#DCF5EA',align='center')
    red = fmt(bold=True,font_color='#A33B24',bg_color='#FFE8DB',align='center')
    def page(tab,label,info,widths):
        g = book.add_worksheet(tab)
        g.set_zoom(90)
        g.set_landscape()
        g.fit_to_pages(1,0)
        g.set_tab_color('#11685F' if tab=='先看这里' else '#344D69')
        g.set_default_row(21)
        g.set_margins(.25,.25,.4,.4)
        g.hide_gridlines(2)
        for j,w in enumerate(widths):
            g.set_column(j,j,w)
        g.merge_range(0,0,0,len(widths)-1,label,title)
        g.set_row(0,38)
        g.merge_range(1,0,1,len(widths)-1,info,note)
        g.set_row(1,36)
        return g
    def rows(g,start,cols,kinds,seq,filtering=True):
        assert len(cols.split())==len(kinds)
        g.write_row(start,0,cols.split(),header)
        g.set_row(start,26)
        for i,values in enumerate(seq,1):
            for j,(value,kind) in enumerate(zip(values,kinds,strict=True)):
                form = {'先走对':green,'先走反':red}.get(value,data[i%2,kind])
                g.write(start+i,j,float(value) if kind!='s' and value is not None else value,form)
        if filtering:
            g.autofilter(start,0,start+i,len(kinds)-1)
            g.freeze_panes(start+1,2)
            g.repeat_rows(0,start)
    main = list(records('results/main.csv'))
    chosen = [r for r in main if r['period']=='recent' and r['side']=='0' and r['method']=='three']
    top = page('先看这里','V22   /   第二轮       信号发出后，价格先走哪边？',
               '先留 1 分钟看盘，再观察 15 分钟。多看先涨 0.2%，空看先跌 0.2%。先走反后又回来，仍记为先走反。两所都没有通过预先设定的验证条件。',
               [14,15,14,14,14,14,17,18])
    top.fit_to_pages(1,1)
    top.merge_range('A4:H4','01    新模型给出方向以后     ·     最近 92 天历史模拟',band)
    rows(top,4,'交易所 给出方向 先走对 先走反 未走够 同分钟不明 判清后正确率 全部中先对占比','snnnnnpp',
         ([V[r['venue']],*[r[x] for x in 'sent correct wrong untouched ambiguous accuracy all_hit'.split()]]
          for r in chosen),False)
    top.merge_range('A8:H8','判清后正确率 = 先走对 ÷（先走对 + 先走反）。最后一列把所有已给出方向的记录都算入分母。',note)
    top.merge_range('A10:H10','02    相同时间、相同距离、相同等待时间      ·     只比较已经判清的方向',band)
    pairs = list(records('results/paired.csv'))
    rows(top,10,'交易所 判清次数 原方向 仅价格 新判断 提升幅度 提升下界 提升上界','snpppppp',
         ([V[r['venue']],*[r[x] for x in 'n D1 price accuracy gain gain_lo gain_hi'.split()]]
          for r in pairs),False)
    top.merge_range('A14:H14','提升幅度为新判断减原方向，按正确率之差表示。两个 98.75% 区间都包含零，现有证据不足以认定改善稳定。',note)
    top.set_row(13,33)
    top.merge_range('A16:H16','03    怎样看后面的表',band)
    for j,msg in enumerate([
        '“等多久”把所有发出方向的记录都计入分母。未走够表示截至这个时刻，两边都没走到 0.2%。',
        '“分多空”可比较原模型与新判断。原预警只在原门槛触发时记录，和原方向全时测验的样本不同。',
        '逐笔页显示北京时间。近期按 UTC 信号 K 线开盘日从 2026-09-17 起，方向题到 12-17，原预警到 12-15。',
        '记录来自回放。观察线仅用来核对方向，不代表成交、个人收益或盈利概率。'],16):
        top.merge_range(j,0,j,7,msg,note)
        top.set_row(j,29)
    g = page('等多久','01    发出判断后要等多久？','近期样本。分钟数从留给看盘的 1 分钟结束后开始计算。各列占比的分母均为该组全部方向判断。',
             [14,16,14,13,13,13,13,13,15,15,15,15])
    rows(g,2,'交易所 模型 分钟数 判断数 先对 先反 不明 未走够 先对占比 先反占比 不明占比 未走够占比','ssnnnnnnpppp',
         ([V[r['venue']],RULE[r['method']],*[r[x] for x in 'minutes n right wrong ambiguous waiting right_share wrong_share ambiguous_share waiting_share'.split()]]
          for r in records('diagnostics/wait.csv') if r['method'] in RULE))
    for title2,stats in [('分多空',main),('换个标准',records('results/sensitivity.csv'))]:
        g = page(title2,'02    '+title2,'近期。默认留 1 分钟，观察 15 分钟，向上、向下都以 0.20% 为准。换个标准时每次只调整一项。',
                 [14,18,17,12,12,12,12,12,13,13,17,18])
        rows(g,2,'交易所 模型 标准 方向 判断数 判清 先对 先反 未走够 不明 判清后正确率 全部中先对占比','ssssnnnnnnpp',
             ([V[r['venue']],RULE[r['method']],CASE[r['case']],SIDE[r['side']],
               *[r[x] for x in 'sent decided correct wrong untouched ambiguous accuracy all_hit'.split()]]
              for r in stats if r['period']=='recent' and r['method'] in RULE))
    for tab,method in [('新判断逐笔','three'),('原预警逐笔','alert')]:
        g = page(tab,'03    '+tab,'基准价为信号后 1 分钟的开盘价。最大逆向仅统计首次触及前的完整分钟，未触及则统计全部 15 分钟。第几分钟为空代表未触及。',
                 [14,25,12,12,16,16,15,14,15,17])
        rows(g,2,'交易所 信号时间（北京） 时段 方向 基准价 结果 第几分钟 先到哪边 原方向 最大逆向','ssssd snssp'.replace(' ',''),items(method))
    book.close()
    check = load_workbook(path,read_only=True,data_only=True)
    for tab,method in [('新判断逐笔','three'),('原预警逐笔','alert')]:
        for row,raw in zip(check[tab].iter_rows(min_row=4,values_only=True),items(method),strict=True):
            for a,b in zip(row,raw,strict=True):
                assert (abs(a-b)<1e-9 if isinstance(b,float) else a==b)
        print(tab,check[tab].max_row-3)
    check.close()


if __name__=='__main__':
    build(Path(sys.argv[1]))
