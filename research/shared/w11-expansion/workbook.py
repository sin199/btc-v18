"""Build a reader's copy from frozen tables. Requires XlsxWriter 3.2.9."""
import csv
import gzip
import sys
from pathlib import Path
from datetime import datetime
import xlsxwriter

ROOT = Path(__file__).resolve().parent


def records(file):
    path = ROOT/file
    with (gzip.open if file.endswith('.gz') else open)(path,'rt',encoding='utf-8') as f:
        yield from csv.DictReader(f)


def build(path):
    assert not path.exists()
    wb = xlsxwriter.Workbook(path,{'strings_to_urls':False,'strings_to_formulas':False})
    wb.set_properties(dict(title='BTC · W11 | 波动、方向和发信时机',created=datetime(2026,12,18)))
    fmt = lambda **x:wb.add_format(dict(font_name='Microsoft YaHei',font_size=10,valign='vcenter',**x))
    title = fmt(bg_color='#11304A',font_color='white',bold=True,indent=1)
    note = fmt(bg_color='#EAF1F7',font_color='#22436A',indent=1,text_wrap=True)
    head = fmt(bg_color='#10695F',font_color='white',bold=True,align='center')
    small = fmt(bg_color='#E3F5F0',font_color='#0E544C',bold=True,indent=1)
    styles = {}
    for n,c in enumerate(['#FFFFFF','#F2F6FA']):
        for key,form in dict(s='General',n='#,##0',pct='0.00%',bp='0.00;[Red](0.00);0.00',
                             prob='0.000000;[Red](0.000000);0.000000').items():
            styles[n,key] = fmt(bg_color=c,font_color='#183448',num_format=form,
                                align='left' if key=='s' else 'right',indent=1)

    def sheet(name,caption,hint,widths):
        ws = wb.add_worksheet(name)
        ws.hide_gridlines(2)
        ws.set_zoom(90)
        ws.set_tab_color('#13786D')
        for j,w in enumerate(widths):
            ws.set_column(j,j,w)
        last = min(8,len(widths)-1)
        ws.merge_range(0,0,0,last,caption,title)
        ws.merge_range(1,0,1,last,hint,note)
        ws.set_row(0,32)
        ws.set_row(1,36)
        ws.set_landscape()
        ws.fit_to_pages(1,0)
        ws.repeat_rows(0,3)
        return ws

    def write(ws,i,row,types):
        ws.set_row(i,20)
        for j,(v,t) in enumerate(zip(row,types,strict=True)):
            data = None if v=='' else str(v) if t=='s' else float(v)
            ws.write(i,j,data,styles[i%2,t])

    def table(name,hint,fields,rows):
        names,labels,types,widths = zip(*fields)
        ws = sheet(name,'W11    /    '+name,hint,widths)
        ws.freeze_panes(4,3)
        ws.write_row(3,0,labels,head)
        ws.set_row(3,24)
        for i,r in enumerate(rows,4):
            write(ws,i,[r[key] for key in names],types)
        ws.autofilter(3,0,i,len(labels)-1)

    ws = sheet('结论','BTC    /    W11      安静之后的波动、方向和发信时机',
        '2025 和 2026 年各自取 3 月 21 日至 12 月 15 日，按开盘所在 UTC 日切分。两所分别滚动训练。历史研究，未改动 V19。',[15,13,14,14,15,14,14,16,17])
    ws.freeze_panes(3,2)
    ws.merge_range('A4:I4','01    量价结构让安静时的波动概率误差下降约 1%。没有验证出稳定的多空方向优势。',small)
    ws.write_row('A5',['交易所','年份','有效行','移动发生率','Vol 损失','Shape 损失','相对减少','差值下界','差值上界'],head)
    rows = [r for r in records('results/paired.csv') if (r['period'],r['model'],r['target'],r['group'])==('full','Shape','a','quiet')]
    venue = dict(bn='币安',okx='OKX')
    year = dict(recent=2026,earlier=2025)
    for i,r in enumerate(rows,5):
        write(ws,i,[venue[r['venue']],year[r['year']],r['n'],r['observed'],r['brier_ref'],r['brier'],
                    float(r['gain'])/float(r['brier_ref']),r['low'],r['high']],
              's s n pct prob prob pct prob prob'.split())
    ws.merge_range('A11:I11','02    固定 Shape 发信时刻，允许事后任选方向，仍覆盖不到六分之一的启动事件。',small)
    ws.write_row('A12',['交易所','年份','事件数','命中数','上限次数','捕捉率','捕捉上限','毛均值 bp','净均值 bp'],head)
    for i,r in enumerate((r for r in records('supplement/clocks.csv') if r['clock']=='Shape'),12):
        write(ws,i,[venue[r['venue']],year[r['year']],r['events'],r['hits'],r['best'],
                    int(r['hits'])/int(r['events']),int(r['best'])/int(r['events']),r['gross'],r['net']],
              's s n n n pct pct bp bp'.split())
    for i,message in enumerate([
            '移动指 T+5 分钟开盘至 T+60 分钟收盘绝对涨跌至少 0.5%。损失是 Brier 均方误差，区间为 Vol 减 Shape 的 98.75% 配对区间。',
            '启动事件沿用 W09 的一小时 1% 规则。发出后等 5 分钟入场，每边手续费 5 bp、滑点 2 bp。上限不能用于交易。括号表示负值。',
            'earlier 和 recent 分别为 2025、2026 的评估期。full 为 270 天，prior 和 main 为分开回放的前 180 天及后 90 天，tail 为额外两天。不可相加。',
            '汇总中 1 为多，−1 为空，0 为合计。Clean 取自 W10 的 V19 重建。空白为无分母或未评估。误报按未配对提醒计，和方向错误分开。',
            '概率表中 a 代表移动，d 代表方向，quiet 代表低波动。realized50 仅用于事后分组。逐条提醒和漏报表为连续 270 天的 Shape 回放。'],17):
        ws.set_row(i,31)
        ws.merge_range(i,0,i,8,message,note)
    base = [('venue','市场','s',11),('year','年份','s',12)]
    period = base+[('period','评估段','s',12)]
    method = period+[('method','方法','s',17),('side','方向','n',10)]
    def fields(items,style='n'):
        return [(k,t,style,15) for k,t in items]
    table('发信结果','每笔平均，不按账户累计。净值包含费滑。末 90 天另附含资金费值。方法名中下划线左侧决定时点，右侧决定方向。',
          method+fields([('sent','发信'),('events','事件'),('hits','命中'),('early','提前')])+
          fields([('recall','捕捉率'),('false_rate','误报率'),('miss_rate','漏报率'),('signal_accuracy','发信正确率'),
                  ('accuracy','延迟正确率'),('positive','净正比例')],'pct')+
          fields([('gross_bp','毛 bp'),('net_bp','净 bp'),('ex_best_bp','去最佳 bp'),('funded_bp','含资金费 bp')],'bp'),
          records('results/summary.csv'))
    gains = fields([('brier_ref','基准损失'),('brier','候选损失'),('gain','误差减少'),('low','下界'),('high','上界')],'prob')
    pair = [('model','候选','s',13),('ref','基准','s',13)]
    table('概率检验','只有 Shape 相对 Vol 在 full、quiet、a 的四组检验是预登记主问题。其他区间作诊断，正差值有利。',
          period+pair+[('target','目标','s',10),('group','分组','s',16),('n','有效行','n',12)]+gains+
          fields([('observed','实际均值'),('prediction','预测均值'),('dir_correct','方向正确率')],'pct'),
          records('results/paired.csv'))
    table('特征拆解','补充分析。Range 仅加高低区间，Volume 仅加相对成交量，Both 两者一起加，均使用 Vol 基础输入。',
          base+pair+[('group','分组','s',13),('n','有效行','n',12)]+gains,records('supplement/ablation.csv'))
    table('成本延迟','成交延迟按分钟，手续费与滑点按每边基点。所有组合都在原定时刻出场。仅列有提醒的组别。',
          method+fields([('delay','等待分钟'),('fee','手续费 bp'),('slip','滑点 bp'),('sent','提醒')])+
          fields([('accuracy','正确率'),('positive','净正比例')],'pct')+[('net_bp','净均值 bp','bp',15)],
          records('results/stress.csv'))
    def full(n):
        return (r for r in records('results/'+n+'.csv.gz') if r['period']=='full' and r['method']=='Shape')
    table('逐条提醒','UTC 收盘发信。i 为年份内的五分钟索引，e 对应配对事件索引。未匹配见原因列。事后列不能用于入场。',
          base+[('utc','发信 UTC','s',25),('i','发信 i','n',13),('side','方向','n',10)]+
          fields([('score','移动概率'),('cut','阈值'),('p_up','看多概率')],'pct')+
          fields([('gross','毛 bp'),('net_bp','净 bp')],'bp')+[('e','事件 e','n',13),('reason','配对结果','s',24)],full('alerts'))
    table('逐次事件','按事件终点列出。首动和发信均为五分钟索引。没有匹配的事件保留空白发信栏。原因代码见报告。',
          base+[('utc','终点 UTC','s',25),('e','事件 e','n',13),('side','方向','n',10)]+
          fields([('first','首动'),('slots','可选时点'),('above','过门槛'),('i','发信 i')])+
          [('reason','配对结果','s',21),('early_reason','提前结果','s',21)],full('events'))
    table('与V19合并','事后诊断。先分别发信，合并时同时刻优先 Clean，统一跳过六根。仅 Shape 提前计入 Clean 虽命中却不够早的情况。',
          [('venue','市场','s',12),('period','分段','s',12)]+fields([
          ('events','事件'),('shared','都提前'),('shape_only','仅 Shape'),('clean_only','仅 Clean'),
          ('clean_early','Clean 提前'),('merge_early','合并提前'),('new_early','新增提前'),
          ('lost_early','丢失提前'),('clean_false','Clean 误报'),('merge_false','合并误报')])+
          fields([('clean_early_f1','原提前 F1'),('merge_early_f1','新提前 F1')],'pct')+
          [('merge_net_bp','合并净 bp','bp',16)],records('overlap/comparison.csv'))
    wb.close()


if __name__=='__main__':
    build(Path(sys.argv[1]))
