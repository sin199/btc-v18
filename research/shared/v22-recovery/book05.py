"""Produce the Chinese workbook from the frozen ledgers. No modeling dependencies."""
import csv
from datetime import datetime,timezone,timedelta
from functools import lru_cache
import gzip
from pathlib import Path
import sys
import openpyxl
import xlsxwriter

ROOT = Path(__file__).resolve().parent
EX = {'bn':'币安','okx':'OKX'}
FEED = dict(legacy='V15 原版',refit='滚动重训')
ORDER = [(k,t) for t in FEED for k in EX]
SIDE = {'1':'多','-1':'空','0':'观望'}
BAND = dict(near='低于半倍',middle='半倍至不足一倍',far='一倍至不足两倍',very_far='两倍及以上')
GROUP = dict(all='全部',long='多',short='空',separate='去重叠',below='走反',flat='平价',
             aligned='顺势',opposed='逆势',month1='前 30 天',month2='中 30 天',month3='末 30 天',
             keep='保留',watch='观望',**{'range':'震荡'},**BAND)
METHOD = dict(source='原方向',price='价格与量投票',flow='含主动量投票',agree='双方一致')


def load(path):
    p = ROOT/path
    with (gzip.open(p,'rt') if p.suffix=='.gz' else p.open()) as f:
        return list(csv.DictReader(f))


def which(r):
    return [EX[r['venue']],FEED[r['track']]]


def nums(r,*keys):
    return [float(r[key]) if r[key] else None for key in keys]


def date(r):
    return datetime.fromtimestamp(int(r['stamp'])/1000,timezone(timedelta(hours=8))).replace(tzinfo=None)


def create(path,case):
    wb = xlsxwriter.Workbook(path)
    wb.set_properties(dict(title='BTC 永续研究 | V22 第五轮',author='BTC 共享研究',
                           created=datetime(2026,12,19)))
    navy,teal,sky = '#152E45','#006E68','#E7F4F2'
    def fmt(color=navy,bg='white',size=11,bold=False,**kw):
        return wb.add_format(dict(font_name='Microsoft YaHei',font_size=size,font_color=color,
                                 bg_color=bg,bold=bold,valign='vcenter',**kw))
    title = fmt('white',navy,16,True,indent=1)
    bar = fmt('white',teal,11,True,indent=1)
    note = fmt(navy,sky,11,indent=1,text_wrap=True)
    head = fmt('white','#295675',11,True,align='center',text_wrap=True)
    specs = dict(s='General',i='#,##0',p='0.0%',t='yyyy-mm-dd hh:mm',n='#,##0.0',
                 d='0.00000;-0.00000;0.00000',b='+0.00;-0.00;0.00',x='0.00')
    @lru_cache(None)
    def style(code,odd):
        return fmt(navy,'#F1F6F9' if odd else 'white',align='center',num_format=specs[code])
    def put(sh,row,values,types):
        assert len(values)==len(types)
        for j,(v,kind) in enumerate(zip(values,types)):
            sh.write(row,j,v,style(kind,row%2))
        sh.set_row(row,23)
    def sheet(name,heading,intro,widths):
        sh = wb.add_worksheet(name)
        sh.hide_gridlines(2)
        sh.set_zoom(90)
        sh.set_tab_color(teal if name in ['先看这里','分钟图','走反明细'] else '#295675')
        sh.set_landscape()
        sh.set_margins(.35,.35,.5,.5)
        sh.fit_to_pages(1,0)
        sh.set_footer('&LV22  /  05    历史研究&R&P  /  &N')
        for j,width in enumerate(widths):
            sh.set_column(j,j,width)
        last = min(9,len(widths))-1
        sh.merge_range(0,0,0,last,heading,title)
        sh.merge_range(1,0,1,last,intro,note)
        sh.set_row(0,39)
        sh.set_row(1,44)
        return sh
    def grid(name,heading,intro,widths,fields,types,data,freeze=2):
        assert len(widths)==len(fields)==len(types),name
        sh = sheet(name,heading,intro,widths)
        sh.write_row(2,0,fields,head)
        sh.set_row(2,37)
        sh.repeat_rows(0,2)
        sh.freeze_panes(3,freeze)
        for i,values in enumerate(data,3):
            put(sh,i,values,types)
        sh.autofilter(2,0,len(data)+2,len(types)-1)
    def banner(sh,r,txt,format=bar,h=30):
        sh.merge_range(r,0,r,8,txt,format)
        sh.set_row(r,h)

    groups = load('results/groups.csv')
    init = load('initial/summary.csv')
    sh = sheet('先看这里','V22   /   持有半小时，方向走反后会怎样？',
        'BTC 永续合约   ·   2026 年 9 月 17 日至 12 月 15 日，按 UTC 开盘日分组   ·   发信后等一分钟   ·   仅历史模拟',
        [12,16,14,15,15,14,14,14,16])
    sh.freeze_panes(2,0)
    banner(sh,3,'01    首次判断    /    在原信号出现的时刻，换用此前 40 段类似走势投票')
    sh.write_row(4,0,['交易所','来源','总数','原方向对','原正确率','投票发出','投票观望','投票对','发出后正确率'],head)
    sh.set_row(4,30)
    banner(sh,10,'02    半小时未对的记录    /    只看这部分的后续变化。前三十分钟的判分不变。')
    sh.write_row(11,0,['交易所','来源','未对数','曾恢复','连续 5 分钟\n恢复','45 分钟对','60 分钟对','60 分钟\n恢复率','新 30 分钟\n同向率'],head)
    sh.set_row(11,39)
    for j,(k,t) in enumerate(ORDER):
        r, = [v for v in init if (v['venue'],v['track'],v['method'],v['group'],v['h'],v['wait'])==
              (k,t,'flow','all','30','1')]
        n,old = nums(r,'n','original_right')
        put(sh,5+j,which(r)+[n,old,old/n]+nums(r,'sent','watch','right','accuracy'),'ssiipiiip')
        r, = [v for v in groups if (v['venue'],v['track'],v['group'])==(k,t,'all')]
        put(sh,12+j,which(r)+nums(r,'n','ever','streak','n45','n60','recover','new_rate'),'ssiiiiipp')
    banner(sh,17,'03    怎么理解这些数字')
    for j,txt in enumerate([
        '曾恢复指后半小时至少有一分钟收在原起点的有利一侧，盘中出现过不保证能按该价格成交。连续 5 分钟指连续五个一分钟收盘。',
        '60 分钟恢复率仍用最初价格。新 30 分钟从前段判分后再等一分钟，重新起算。两者回答不同的问题。',
        '离原价近的信号更容易恢复。简单的零漂移价格模型已能解释这种差异，不能据此预测新一段的涨跌。',
        '原版 V15 的训练截止不可核实。重训版为独立重建。两所和两来源都可能重叠，不得将行数当作独立试验次数。',
        '用「分钟图」看一个真实历史例子。用「首次明细」查全部判断，用「走反明细」看半小时未对的后续变化。']):
        banner(sh,18+j,txt,note,37)
    sh.fit_to_pages(1,1)
    plot = wb.add_worksheet('分钟图')
    plot.hide_gridlines(2)
    plot.set_tab_color(teal)
    plot.set_landscape()
    plot.fit_to_pages(1,1)
    plot.insert_image('A1',str(case/'case.png'),{'x_scale':.92,'y_scale':.92,
        'description':'2026 年 12 月 19 日币安两次判断的一分钟收盘价与三个判定时刻'})
    plot.print_area('A1:Q32')
    rows = []
    for r in groups:
        if r['n']=='0':
            continue
        n = int(r['n'])
        rows.append(which(r)+[GROUP[r['group']],n]+nums(r,'ever','streak','faded','both','only45',
                                                     'only60','neither','recover','new_rate'))
    grid('恢复分组','01   /   回到有利一侧后，能维持多久',
         '只统计持有满 30 分钟时未对的记录。曾恢复但最终未对归入「又失去」。距离为走反的基点数除以按前一小时波动估计的半小时幅度。',
         [12,16,21,11,13,14,13,12,13,13,14,15,15],
         ['交易所','来源','分组','条数','曾恢复','连续五分','又失去','45 和 60\n都对','仅 45 对','仅 60 对','两次均未对','60 分钟\n恢复率','新 30 分钟\n同向率'],
         'sssiiiiiiiipp',rows)
    rows = []
    for r in init:
        if r['wait']=='1' and r['group'] in ['all','long','short','range']:
            rows.append(which(r)+[METHOD[r['method']],GROUP[r['group']]]+
                        nums(r,'h','n','sent','watch','right','accuracy','fixed','spoiled','removed_right','net'))
    grid('首次方向','02   /   首次方向模型比较',
        '相同时钟比较各方法。多空按候选输出方向分组。「纠正」和「改错」仅统计实际发出的方向。「漏掉对的」指原方向本对却变成观望。净变化为平均基点。',
        [12,16,21,13,12,12,12,12,13,15,12,12,15,14],
        ['交易所','来源','方法','分组','分钟','总数','发出','观望','正确','发出正确率','纠正','改错','漏掉对的','净变化'],
        'ssssiiiiipiiib',rows)
    rows = []
    for r in load('results/costs.csv'):
        if r['n']=='0':
            continue
        rows.append(which(r)+['原价' if r['origin']=='original' else '重新起算',GROUP[r['group']]]+
                    nums(r,'wait','hold','n','right','accuracy','gross','funding','net','stress','positive_rate'))
    grid('走反后费用','03   /   前段未对的费用对照',
        '变化单位为每条平均基点，100 基点为 1%。每边手续费和滑点为 5 和 2，压力为 10 和 5，含跨期资金费。该组只有半小时后才能确定。',
        [12,16,15,21,12,12,12,12,14,13,13,13,14,15],
        ['交易所','来源','起点','分组','等待\n分钟','观察\n分钟','条数','正确','正确率','毛变化','资金费','净变化','压力净变化','净值为正'],
        'ssssiiiipbbbbp',rows)
    rows = []
    for r in load('results/tests.csv'):
        rows.append(which(r)+[dict(A='恢复 · 距离与常数',B='恢复 · 完整与距离',C='新方向 · 完整与常数')[r['test']]]+
                    nums(r,'n','old','new','gain','lo','hi')+['通过' if r['passed']=='True' else '未通过'])
    grid('模型检验','04   /   从半小时判分时刻再估计',
        '概率平方误差越小越好，增益等于对照减候选。99.5833% 区间下界全为正才通过。距离对常数有效，换成无漂移价格对照后没有优势。',
        [12,16,26,12,15,15,15,16,16,14],
        ['交易所','来源','比较','条数','对照误差','候选误差','增益','区间下界','区间上界','此组结果'],
        'sssiddddds',rows)
    rows = []
    for r in load('results/candidates.csv.gz'):
        status = lambda name: '是' if r[name]=='1' else '否'
        rows.append([date(r),*which(r),SIDE[r['side']],GROUP[r['regime']],BAND[r['band']],
            *nums(r,'entry','close30','close45','close60'),status('ever'),*nums(r,'first'),status('streak'),
            status('d45'),status('d60'),SIDE[r['choice']],status('fresh'),*nums(r,'dist_end','full_new','i')])
    rows.sort(key=lambda r:r[0],reverse=True)
    grid('走反明细','05   /   逐条核对走反的 1,201 条记录',
        '时刻为原判断时间。首次恢复分钟数从起点算，空白为未恢复。再判断取自研究模型，新段同向始终与原方向比较。后两列分数是回放估计，未做前瞻验证。',
        [23,12,16,12,13,20,15,15,15,15,12,15,14,12,12,13,13,14,14,13],
        ['北京时间','交易所','来源','原方向','行情','走反距离','基准','30 分钟','45 分钟','60 分钟','曾恢复','首次恢复\n分钟','连续五分','45 对','60 对','再判断','新段同向','恢复估计','新段估计','原序号'],
        'tsssssnnnnsisssssppi',rows,3)
    rows = []
    for r in load('initial/ledger.csv.gz'):
        rows.append([date(r),*which(r),GROUP[r['regime']],SIDE[r['side']],
                    *['对' if r['d'+h]=='1' else '未对' for h in ('30','45','60')],
                    *[SIDE[r['flow'+h]] for h in ('30','45','60')],
                    SIDE[r['price30']],*nums(r,'flow_vote30','i')])
    rows.sort(key=lambda r:r[0],reverse=True)
    grid('首次明细','06   /   全部 2,696 条首次判断',
        '三个原结果均按原始方向判分。投票结果独立取 40 段相似行情的涨跌净票，平票为观望。第一次判断不含之后的复核或恢复信息。',
        [23,12,16,12,12,13,13,13,14,14,14,15,15,13],
        ['北京时间','交易所','来源','行情','原方向','原 30 分','原 45 分','原 60 分','投票 30','投票 45','投票 60','价格量 30','主动量版本\n30 净票','原序号'],
        't'+'s'*11+'ii',rows,3)
    wb.close()
    check(path)


def check(path):
    wb = openpyxl.load_workbook(path,read_only=True,data_only=True)
    assert len(wb.sheetnames)==8
    summary = list(wb['先看这里'].values)
    a = list(wb['首次明细'].values)[3:]
    z = list(wb['走反明细'].values)[3:]
    assert len(a)==2696 and len(z)==1201
    assert {(r[1],r[2],r[-1]) for r in a if r[5]=='未对'}=={(r[1],r[2],r[-1]) for r in z}
    for j,(k,t) in enumerate(ORDER):
        filt = lambda r:r[1:3]==(EX[k],FEED[t])
        initial = [r for r in a if filt(r)]
        study = [r for r in z if filt(r)]
        assert len(initial)==summary[5+j][2] and len(study)==summary[12+j][2]
        assert sum(r[5]=='对' for r in initial)==summary[5+j][3]
        assert sum(r[8]=='观望' for r in initial)==summary[5+j][6]
        assert sum(r[14]=='是' for r in study)==summary[12+j][6]
        assert sum(r[10]=='是' for r in study)==summary[12+j][3]
    for tab in wb:
        assert all(c.data_type!='e' for row in tab for c in row)
    print('readback passed',wb.sheetnames)
    wb.close()


if __name__=='__main__':
    create(Path(sys.argv[1]),Path(sys.argv[2]))
