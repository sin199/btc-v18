"""Build and read back the compact Mandarin workbook from saved tables only."""
import csv
from datetime import datetime, timezone
import gzip
from pathlib import Path
import sys
import xlsxwriter
from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
VENUE = {'bn':'币安','okx':'OKX'}
GROUP = {'D1':'方向测验','alert':'预警'}
PERIOD = {'early':'早期','recent':'近期','all':'全样本'}
SIDE = {'0':'合计','1':'多','-1':'空'}
RULE = {**{'h'+str(h):str(h)+' 分钟' for h in (5,15,30,55,60,120)},
        'bracket':'止盈止损','reverse':'连续反向','combo':'组合退出'}
COLORS = ['#F1F5F8','#FFFFFF']


def source(name):
    with (HERE/name).open() as f:
        return list(csv.DictReader(f))


def alert_rows():
    for k in VENUE:
        with gzip.open(HERE/f'results/{k}-alert.csv.gz','rt') as f:
            for z in csv.DictReader(f):
                t = (1765843200+(int(z['i'])+1)*300)
                yield [VENUE[k],datetime.fromtimestamp(t,timezone.utc).strftime('%Y-%m-%d %H:%M'),
                       SIDE[z['side']],float(z['entry']),float(z['h55']),float(z['combo']),
                       float(z['combo'])-float(z['h55']),float(z['mfe55']),float(z['mae55']),
                       ['到期','止损','止盈','反向'][int(z['why'])],
                       (int(z['end'])-int(z['i'])-2)*5]


def build(path):
    book = xlsxwriter.Workbook(path)
    book.set_properties({'title':'V22 · 退出时机与收益','created':datetime(2026,12,18)})
    def style(**props):
        return book.add_format({'font_name':'Microsoft YaHei','font_size':10,
                                'valign':'vcenter','font_color':'#16324A',**props})
    title = style(font_size=16,bold=True,bg_color='#102C43',font_color='white',indent=1)
    note = style(font_size=10,bg_color='#E7F1F6',text_wrap=True,indent=1)
    band = style(font_color='white',bold=True,bg_color='#15655F',indent=1)
    hdr = style(bg_color='#30546E',font_color='white',bold=True,align='center')
    formats = {(p,j):style(bg_color=color,align='center',num_format=n)
               for p,color in enumerate(COLORS)
               for j,n in [('s','General'),('i','#,##0'),('p','0.0%'),('b','0.00;[Red](0.00);0.00')]}
    def page(tab,head,text,widths):
        sh = book.add_worksheet(tab)
        sh.hide_gridlines(2)
        sh.set_zoom(90)
        sh.set_landscape()
        sh.fit_to_pages(1,0)
        sh.set_margins(.3,.3,.4,.4)
        sh.set_default_row(21)
        sh.set_tab_color('#15655F' if tab=='结论' else '#54758C')
        sh.repeat_rows(0,2)
        for j,width in enumerate(widths):
            sh.set_column(j,j,width)
        sh.merge_range(0,0,0,len(widths)-1,head,title)
        sh.set_row(0,39)
        sh.merge_range(1,0,1,len(widths)-1,text,note)
        sh.set_row(1,34)
        return sh
    def table(sh,top,labels,kinds,items,filters=False):
        assert len(labels)==len(kinds)
        sh.write_row(top,0,labels,hdr)
        sh.set_row(top,25)
        for n,values in enumerate(items,1):
            assert len(values)==len(kinds)
            for j,(val,kind) in enumerate(zip(values,kinds,strict=True)):
                if kind!='s' and val!='':
                    val = float(val)
                sh.write(top+n,j,val,formats[n%2,kind])
        if filters:
            sh.autofilter(top,0,top+n,len(labels)-1)
            sh.freeze_panes(top+1,2)
    sheet = page('结论','V22   /   01     提前退出能让预警赚钱吗？',
        '未通过。近期两所九种退出规则扣费后平均均亏损。组合退出减轻了大额亏损，也让部分原本能恢复的信号提前离场。',
        [15,17,15,15,15,15,16,16])
    sheet.fit_to_pages(1,1)
    sheet.set_row(3,25)
    sheet.merge_range('A4:H4','01    同一批信号，换退出方式后每笔平均变化多少？    单位为基点',band)
    pairs = source('results/paired.csv')
    table(sheet,4,'交易所 样本 笔数 原退出 组合退出 差值 差值下界 差值上界'.split(),'ssibbbbb',
          [[VENUE[r['venue']],GROUP[r['stream']],*[r[x] for x in
            'n base combo change change_lo change_hi'.split()]] for r in pairs])
    sheet.merge_range('A10:H10','差值为组合减原退出。区间按 7 天成块抽样，置信水平为 98.75%。四个区间都覆盖零。',note)
    sheet.merge_range('A12:H12','02    预警一度盈利，等看得见、来得及退出时还剩多少？    事后诊断',band)
    samples = [r for r in source('follow/realization.csv') if r['period']=='recent'
               and r['stream']=='alert' and r['orientation']=='1']
    table(sheet,12,'交易所 到期没赚 曾够成本 收盘够成本 来得及退出 转成净赚 原胜率 新胜率'.split(),'siiiiipp',
          [[VENUE[r['venue']],*[r[x] for x in 'nonwins touched_loss closed_loss actionable_loss rescued base_win new_win'.split()]]
           for r in samples])
    sheet.merge_range('A16:H16','看见第一次收盘净赚后等 5 分钟退出，胜率提高，但两所每笔均值都更差。上表最后两列按全部预警计算。',note)
    sheet.set_row(15,34)
    sheet.merge_range('A18:H18','03    怎样看后面的表',band)
    for i,text in enumerate([
        '方向测验每 5 分钟回答一次，覆盖一年。预警来自 270 天历史回放。两组样本会重叠，不能把每笔结果直接累加。',
        '近期按信号所在 K 线的 UTC 开盘日分组，均从 2026-09-17 起。方向测验截至 12-17，预警截至 12-15。',
        '1 基点等于 0.01%。括号表示负值。默认等 5 分钟入场，每边手续费 5 基点、滑点 2 基点。工作簿净值不含资金费。',
        '多空表现可筛选交易所、样本、时段与规则。预警逐笔页完整列出两所 2,404 条记录。所有结果仅供离线研究。'],18):
        sheet.merge_range(i,0,i,7,text,note)
        sheet.set_row(i,28)
    metrics = source('results/metrics.csv')
    sh = page('多空表现','01   /   九种规则与多空拆分',
              '正确率按退出价格是否有利计算。净胜率要求扣费后仍盈利。盈亏比为净赚时平均盈利除以净亏时平均损失的绝对值。',
              [14,15,14,17,12,13,14,14,15,15,15,14,15])
    table(sh,2,'交易所 样本 时段 退出方式 方向 笔数 正确率 净胜率 平均毛利 平均净利 平均净赢 平均净亏 盈亏比'.split(),'sssssippbbbbb',
          ([VENUE[r['venue']],GROUP[r['stream']],PERIOD[r['period']],RULE[r['rule']],SIDE[r['side']],
            *[r[x] for x in 'n accuracy win_rate gross_bp net_bp mean_win mean_loss payoff'.split()]]
           for r in metrics),True)
    sh = page('异动捕捉','02   /   预警命中了多少异动？',
              '沿用原预警时间与方向。误报率按发出的预警计算，漏报率按真实异动计算。一次异动至多匹配一条预警。',
              [14,14,14,13,13,13,13,13,14,14,14])
    table(sh,2,'交易所 时段 方向 预警 异动 命中 误报 漏报 捕捉率 误报率 漏报率'.split(),'sssiiiiippp',
          ([VENUE[r['venue']],PERIOD[r['period']],SIDE[r['side']],
            *[r[x] for x in 'sent events hits false missed capture false_rate miss_rate'.split()]]
           for r in source('results/events.csv')),True)
    sh = page('成本和延迟','03   /   摩擦成本与等待时间',
              '手续费与滑点为单边基点，延迟按分钟计。零延迟仅作为理想边界。每种退出方式的持有时间从入场开始计算。',
              [14,15,14,17,13,13,13,14,14,14,16])
    table(sh,2,'交易所 样本 时段 退出方式 延迟 手续费 滑点 笔数 正确率 净胜率 平均净利'.split(),'ssssiiiippb',
          ([VENUE[r['venue']],GROUP[r['stream']],PERIOD[r['period']],RULE[r['rule']],
            *[r[x] for x in 'delay fee slip n accuracy win_rate net_bp'.split()]]
           for r in source('results/stress.csv')),True)
    sh = page('预警逐笔','04   /   逐条核对原退出与组合退出',
              '时刻为信号收盘时间。最大有利和不利波动均按完整 55 分钟观察，计为正幅度。高低价无法保证成交。持有为组合退出分钟数。',
              [14,24,12,16,14,14,14,16,16,15,12])
    table(sh,2,'交易所 信号时刻（UTC） 方向 入场价 原净利 组合净利 差值 最大有利 最大不利 组合原因 持有'.split(),
          'sssbbbbbbsi',alert_rows(),True)
    book.close()
    check = load_workbook(path,read_only=True,data_only=True)
    assert len(check.sheetnames)==5
    raw = check['预警逐笔'].iter_rows(min_row=4,values_only=True)
    for item,line in zip(alert_rows(),raw,strict=True):
        for a,b in zip(item,line,strict=True):
            assert (a==b if isinstance(a,str) else abs(a-b)<1e-8)
    assert check['多空表现'].max_row==327 and check['成本和延迟'].max_row==975
    check.close()


if __name__=='__main__':
    build(Path(sys.argv[1]))
