"""Build the report graphic and a filterable Chinese review workbook from the published CSVs."""
from pathlib import Path
from datetime import datetime
import csv
import gzip
import sys
import xlsxwriter

HERE = Path(__file__).resolve().parent


def read(path):
    with (gzip.open if path.endswith('.gz') else open)(HERE/path,'rt',encoding='utf-8') as f:
        yield from csv.DictReader(f)


def plot(dest):
    data = {(r['venue'],r['period'],int(r['hour'])):float(r['rate']) for r in read('neighbors/hourly.csv')
            if r['variant']=='archive'}
    svg = ['<svg width="960" height="460" viewBox="0 0 960 460" xmlns="http://www.w3.org/2000/svg">',
           '<rect width="960" height="460" rx="14" fill="#F2F6FA"/>',
           '<g font-family="Arial,Microsoft YaHei,Noto Sans CJK SC,sans-serif" fill="#132D46">']
    def label(x,y,s,size=14,fill='#132D46',anchor='start'):
        svg.append(f'<text x="{x}" y="{y}" fill="{fill}" font-size="{size}" text-anchor="{anchor}">{s}</text>')
    label(34,40,'纽约工作日  ·  等待五分钟后，未来 55 分钟净移动至少 0.5% 的比例',23)
    label(34,68,'各时段按纽约当地时钟取样，包含工作日节假日。虚线为前一年，实线为最近一年。',15)
    for k,left,title,color in [('bn',70,'币安','#006F72'),('okx',541,'OKX','#2755A3')]:
        label(left,106,title,19,color)
        x = lambda h:left+(h-3)*25.7
        y = lambda rate:358-rate*390
        svg.append(f'<rect x="{x(8.5)}" y="122" width="51.4" height="236" fill="#F9E5BB"/>')
        for m in (0,10,20,30,40,50,60):
            yy = y(m/100)
            svg.append(f'<path d="M {left} {yy} h 360" stroke="#CEDAE4" />')
            label(left-10,yy+5,str(m)+'%',13,anchor='end')
        for h in range(3,18,2):
            label(x(h),383,f'{h:02}:15',13,anchor='middle')
        for p,c,dash in [('earlier','#758694','6 4'),('recent',color,'none')]:
            points = ' '.join(f'{x(h)},{y(data[k,p,h])}' for h in range(3,18))
            svg.append(f'<polyline points="{points}" stroke="{c}" stroke-width="3" fill="none" stroke-dasharray="{dash}"/>')
            for h in range(3,18):
                svg.append(f'<circle cx="{x(h)}" cy="{y(data[k,p,h])}" r="3.3" fill="{c}"/>')
        label(left,417,f"最近一年    09:15   {data[k,'recent',9]:.2%}      10:15   {data[k,'recent',10]:.2%}",16,color)
    label(34,445,'W12-NY-01   /   2024-12-18 至 2026-12-17    ·    两段各 261 个工作日    ·    这里只统计幅度，未使用方向筛选。',14)
    svg.append('</g></svg>')
    (dest/'hours.svg').write_text('\n'.join(svg)+'\n')


def build(dest):
    assert not (dest/'hours.svg').exists() and not (dest/'BTC-W12.xlsx').exists()
    dest.mkdir(exist_ok=True,parents=True)
    plot(dest)
    w = xlsxwriter.Workbook(dest/'BTC-W12.xlsx',{'strings_to_urls':False,'strings_to_formulas':False})
    w.set_properties(dict(title='W12 · 纽约时段',created=datetime(2026,12,18)))
    def style(**kw):
        return w.add_format(dict(font_name='Microsoft YaHei',valign='vcenter',font_size=10,**kw))
    title = style(bg_color='#12344E',font_color='white',bold=True,indent=1)
    head = style(bg_color='#006F72',font_color='white',bold=True,align='center')
    note = style(bg_color='#E2EFF5',font_color='#12344E',text_wrap=True,indent=1)
    types = {'t':'General','n':'#,##0','p':'0.00%','b':'0.00;[Red](0.00);0.00'}
    styles = {(j,k):style(bg_color=c,num_format=v,indent=1) for j,c in enumerate(['#FFFFFF','#F1F6FA'])
             for k,v in types.items()}
    labels = dict(bn='币安',okx='OKX',older='早年币安',earlier='前一年',recent='最近一年',prior='前180天',
                  main='末90天',archive='原档',revised='修订诊断',work='周一至五',weekend='周末',
                  summer='夏令时',winter='标准时',mean='相邻均值',True_='是',False_='否')
    base = 'venue 市场 t,period 样本 t,variant 数据 t,'
    def table(name,hint,file,fields):
        sheet = w.add_worksheet(name)
        sheet.set_zoom(90)
        sheet.hide_gridlines(2)
        sheet.freeze_panes(4,3)
        sheet.set_default_row(20)
        sheet.set_row(0,30)
        sheet.set_row(1,38)
        columns = [s.split() for s in (base+fields).split(',')]
        for i,(key,h,kind) in enumerate(columns):
            sheet.set_column(i,i,26 if key in ['utc','reason'] else 16)
            sheet.write(3,i,h,head)
        last = min(7,len(columns)-1)
        sheet.merge_range(0,0,0,last,'W12-NY-01    /    '+name,title)
        sheet.merge_range(1,0,1,last,hint,note)
        for j,r in enumerate(read(file),4):
            for i,(key,h,kind) in enumerate(columns):
                s = r[key]
                if s=='':
                    v = None
                elif kind=='t':
                    v = labels.get(s+'_',labels.get(s,s))
                else:
                    v = float(s)
                sheet.write(j,i,v,styles[j%2,kind])
        sheet.autofilter(3,0,j,len(columns)-1)
        sheet.set_landscape()
        sheet.fit_to_pages(1,0)
        sheet.repeat_rows(0,3)
    table('时段主检验','两年各 261 个周一至五。移动指 T+5 至 T+60 分钟绝对变化至少 0.5%。差值为 09:15 减前后两小时均值。主检验看前一年、最近一年原档周一至五。',
          'results/timing.csv','group 分组 t,n 配对日 n,rate07 07:15 p,rate09 09:15 p,rate11 11:15 p,control 两侧均值 p,gain 差值 p,low 下界 p,high 上界 p')
    table('相邻时段','补充诊断。对照改为相邻一小时。09:15 和 10:15 的差异不明确。','neighbors/paired.csv',
          'ref 对照 t,n 样本 n,center 09:15 p,other 对照发生率 p,gain 差值 p,low 下界 p,high 上界 p')
    table('时段分布','每行取纽约当地时钟某小时的第 15 分钟。只看周一至五，其他时点不构成新增策略。','neighbors/hourly.csv',
          'hour 小时 n,n 有效日 n,count 移动次数 n,rate 移动发生率 p')
    table('方向与费用','方向 1 多、−1 空、0 合计。每边 5 bp 费和 2 bp 滑点。修订诊断和 180 / 90 天与原始样本重叠，不能加总。空白表示未估值或未评估。',
          'results/summary.csv','side 方向 n,sent 提醒 n,priced 可估值 n,accuracy 进场正确率 p,signal_accuracy 发出正确率 p,gross_bp 毛均值bp b,net_bp 净均值bp b,positive 净正占比 p,ex_best_bp 去最佳bp b,low 净下界bp b,high 净上界bp b,events 启动 n,hits 命中 n,early 提前 n,recall 捕捉率 p,false_rate 误报率 p,miss_rate 漏报率 p,best 任选方向上限 n')
    table('逐日波动','g7、g9、g11 分别为 07:15、09:15、11:15 对应的未来有符号变动。前一小时变化用于决定方向。0 代表观望，空白表示缺测。','results/days.csv.gz',
          'date 日期 t,weekday 周一至五 t,dst 夏令时 t,paired 完整配对 t,g7 g7基点 b,g9 g9基点 b,g11 g11基点 b,trailing 前一小时bp b,side 方向 n')
    table('逐条提醒','UTC 时间为发信收盘。方向正确按等待五分钟后入场核对，平价算错。早年币安有一笔到期无成交，保留提醒。','results/alerts.csv.gz',
          'utc 发出时间UTC t,side 方向 n,close 发出价 b,entry 进入价 b,finish 到期价 b,gross 毛bp b,net_bp 净bp b,hit 命中 t,early 提前 t,reason 原因 t')
    table('逐次事件','UTC 时间为一小时移动首次达标的终点。首动在 09:15 后至 10:15 记入窗口。Clean 对照仅在两个分段可用。','results/events.csv.gz',
          'utc 终点UTC t,side 方向 n,start_in_hour 窗口内首动 t,clock_slot 时刻可配 t,sent_slot 已发提醒 t,reason 匹配结果 t,early 提前 t,clean_hit Clean命中 t,clean_early Clean提前 t')
    table('压力测试','延迟按分钟，费用和滑点按每边基点，退出时刻固定。','results/stress.csv',
          'side 方向 n,delay 等待分钟 n,fee 费用bp n,slip 滑点bp n,priced 可估值 n,net_bp 净均值bp b,positive 净正比例 p')
    w.close()


if __name__=='__main__':
    build(Path(sys.argv[1]))
