"""Chinese direction review, built from committed CSV files only."""
import csv,gzip,sys
from pathlib import Path
from datetime import datetime,timezone,timedelta
import xlsxwriter
from openpyxl import load_workbook

HERE=Path(__file__).resolve().parent
VENUE={'bn':'币安','okx':'OKX'}
LABEL={'V15':'V15','V17.1':'V17.1','V22':'V22','Radar':'V15 启动预警','V16':'V16 趋势','V19':'V19 预警'}
SIDE={'1':'多','-1':'空','0':'合计'}
H=(30,45,60)


def read(name):
    f=HERE/name
    with (gzip.open(f,'rt') if f.suffix=='.gz' else f.open()) as fp:
        yield from csv.DictReader(fp)


def rate(r,h):
    n=r['n'+str(h)]
    return r['right'+str(h)]+' / '+n if n!='0' else '待到期'


def clock(i):
    t=1765843200+300*(1+int(i))
    return datetime.fromtimestamp(t,timezone(timedelta(hours=8))).strftime('%m-%d %H:%M')


def fraction(x):
    return float(x)/1e4 if x else None


def detail(daily):
    for r in read('results/day.csv' if daily else 'results/history.csv.gz'):
        v=r['version' if daily else 'method']
        if v not in LABEL or r['delay']!='1':
            continue
        when=r['beijing'][5:] if daily else clock(r['i'])
        shape=r['review'] if daily else ''
        if not shape and v in ['V15','V17.1']:
            shape=r['why']
        yield [VENUE[r['venue']],when,LABEL[v],SIDE[r['side']],shape,r['entry'] or None,
               *[fraction(r['bp'+str(h)]) for h in H],fraction(r['trough']),fraction(r['peak'])]


def build(path):
    w=xlsxwriter.Workbook(path)
    w.set_properties({'title':'BTC 永续方向复盘 · V15 至 V22','created':datetime(2026,12,19)})
    def fmt(**kw):
        return w.add_format(dict({'font_name':'Microsoft YaHei','font_size':10,'valign':'vcenter',
                                 'font_color':'#1D3348'},**kw))
    title=fmt(font_size=16,bold=True,font_color='#FFFFFF',bg_color='#112D47',indent=1)
    note=fmt(bg_color='#E9F3F8',indent=1,text_wrap=True)
    band=fmt(font_color='#FFFFFF',bold=True,bg_color='#12685C',indent=1)
    header=fmt(font_color='#FFFFFF',bg_color='#314F69',align='center',bold=True)
    forms={(j,c):fmt(num_format=m,bg_color=bg,align='center')
           for j,bg in enumerate(['#F0F5F7','#FFFFFF'])
           for c,m in [('s','General'),('i','#,##0'),('a','#,##0.0'),('p','0.00%'),
                       ('r','+0.00%;-0.00%;0.00%')]}
    win=fmt(bg_color='#DAF2E8',font_color='#075345',num_format='+0.00%;-0.00%;0.00%',align='center')
    loss=fmt(bg_color='#FCE8DF',font_color='#9E4021',num_format='+0.00%;-0.00%;0.00%',align='center')
    def page(name,text,hint,widths):
        g=w.add_worksheet(name)
        g.hide_gridlines(2)
        g.set_default_row(22)
        g.set_zoom(90)
        g.set_landscape()
        g.set_margins(.25,.25,.4,.4)
        g.fit_to_pages(1,0)
        g.set_tab_color('#12685C' if name in ('先看这里','当日逐条') else '#345672')
        for i,size in enumerate(widths):
            g.set_column(i,i,size)
        g.merge_range(0,0,0,len(widths)-1,text,title)
        g.set_row(0,38)
        g.merge_range(1,0,1,len(widths)-1,hint,note)
        g.set_row(1,38)
        return g
    def table(g,start,labels,formats,rows,filters=True):
        cols=labels.split()
        assert len(cols)==len(formats)
        g.write_row(start,0,cols,header)
        g.set_row(start,27)
        for i,row in enumerate(rows,1):
            for j,(v,c) in enumerate(zip(row,formats,strict=True)):
                value=(float(v) if c!='s' and v not in (None,'') else v)
                form=forms[i%2,c]
                if c=='r' and value is not None and value!=0:
                    form=win if value>0 else loss
                g.write(start+i,j,value,form)
        if filters:
            g.freeze_panes(start+1,2)
            g.autofilter(start,0,start+i,len(cols)-1)
            g.repeat_rows(0,start)
    day=[r for r in read('results/day_summary.csv') if r['delay']=='1' and r['side']=='0'
         and r['state']=='all' and r['method'] in ('V15','V17.1')]
    main=[r for r in read('results/summary.csv') if r['period']=='recent' and r['state']=='all'
          and r['method'] in ('V15','V17.1','V19','V22')]
    g=page('先看这里','BTC 永续   /   30 到 60 分钟方向复盘',
        '12 月 18 日，币安 V15 标为“震荡观察”的 5 次里有 4 次三个时点都对。近 90 天两所的 V15 在 30 分钟表现较好，延长到 60 分钟后优势缩小。',
        [15,15,15,15,15,15,16,16])
    g.fit_to_pages(1,1)
    g.merge_range('A4:H4','01    北京时间 2026 年 12 月 18 日      /      方向正确数 ÷ 已到期数',band)
    def day_rows(period):
        for r in day:
            if r['period']==period:
                yield [VENUE[r['venue']],r['method'],r['n'],*[rate(r,h) for h in H],r['all_right'],r['all_wrong']]
    labels='交易所 版本 条数 30分钟 45分钟 60分钟 三次都对 三次都错'
    table(g,4,labels,'ssisssii',day_rows('dec18'),False)
    g.merge_range('A11:H11','02    近 90 天历史对照      /      按各自信号时刻等待 1 分钟，再完整持有',band)
    table(g,11,'交易所 版本 条数 30分钟 45分钟 60分钟 三次都对 三次都错','ssi pppii'.replace(' ',''),
          ([VENUE[r['venue']],r['method'],r['n'],*[r['acc'+str(h)] for h in H],r['all_right'],r['all_wrong']]
           for r in main if r['delay']=='1' and r['side']=='0'),False)
    g.merge_range('A22:H22','03    12 月 19 日零点至 08:00      /      各期限只统计已到期记录',band)
    table(g,22,labels,'ssisssii',day_rows('dec19'),False)
    for i,msg in enumerate([
      'V17.1 比 V15 晚 5 分钟复核。二者可能来自同一条判断。V16 趋势模块没有新建立，单独的启动预警不计入 V15 主方向。',
      '历史段为 2026-09-17 至 12-15 的 UTC 信号 K 线开盘日。V15 原始训练截止未能核实。复核和简化重训结果见最后一页。',
      '所有结果均为历史回放。判断看多后价格上涨或看空后价格下跌算对。平价不算对。方向正确率不代表实际成交或收益。'],28):
        g.merge_range(i,0,i,7,msg,note)
        g.set_row(i,30)
    for now,tab in [(True,'当日逐条'),(False,'历史逐条')]:
        g=page(tab,'逐笔对照     /     '+('12 月 18 日及次日早间' if now else '历史 90 天'),
          '北京时间。正数表示走对，负数表示走反，未到期留空。末两列只看持有第 30 至 60 分钟的每分钟收盘，区间未结束时留空。各列均按信号方向换算，不含成本。',
          [14,18,20,11,26,16,14,14,14,17,17])
        table(g,2,'交易所 北京时间 版本 方向 类型 基准价 30分钟 45分钟 60分钟 窗口最差 窗口最好',
              'sssssarrrrr',detail(now))
    g=page('多空和等待','拆开多空及反应时间','等待按分钟计算。0 分钟从信号收盘价算，1 和 5 分钟以相应时刻的开盘价为准。正确率均以全部到期的判断为分母。',
           [15,17,13,13,15,15,15,15,15,15])
    table(g,2,'交易所 模型 等待 方向 条数 30分钟 45分钟 60分钟 三次都对 三次都错','ssisipp pii'.replace(' ',''),
          ([VENUE[r['venue']],r['method'],r['delay'],SIDE[r['side']],r['n'],*[r['acc'+str(h)] for h in H],
            r['all_right'],r['all_wrong']] for r in main))
    g=page('补充核验','跨时期与重训对照','回调和延续均为 V17.1 确认时的分类。R15x、R17x 是训练日期可核验的简化滚动模型，与原版相互独立列示。',
           [14,15,18,17,12,15,15,15,15,15])
    table(g,2,'交易所 版本 时段 类型 条数 30分钟 45分钟 60分钟 三次都对 三次都错','ssssipppii',
          ([VENUE[r['venue']],r['method'],'前90天' if r['period']=='earlier' else '近90天',
            {'continued':'延续','pullback':'回调','all':'合计'}[r['part']],r['n'],
            *[r['acc'+str(h)] for h in H],r['all_right'],r['all_wrong']] for r in read('audit/older.csv')))
    w.close()
    x=load_workbook(path,read_only=True,data_only=True)
    for now,tab in [(True,'当日逐条'),(False,'历史逐条')]:
        for saved,ref in zip(x[tab].iter_rows(min_row=4,values_only=True),detail(now),strict=True):
            for i,(a,b) in enumerate(zip(saved,ref,strict=True)):
                if i>=5 and b is not None:
                    assert abs(a-float(b))<1e-8
                else:
                    assert (a or '')==(b or '')
        print(tab,x[tab].max_row-3)
    x.close()


if __name__=='__main__':
    build(Path(sys.argv[1]))
