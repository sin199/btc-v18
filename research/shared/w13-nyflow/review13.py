"""Chinese workbook and interval chart from frozen W13 output."""
from datetime import datetime
from pathlib import Path
import sys
import csv
import gzip
import xlsxwriter

HERE = Path(__file__).resolve().parent


def records(file):
    with (gzip.open if file.endswith('.gz') else open)(HERE/file,'rt',encoding='utf-8') as f:
        yield from csv.DictReader(f)


def graphic(dest):
    data = {r['venue']:r for r in records('results/tests.csv')
            if r['period']=='recent' and r['lag_min']=='5'}
    s = ['<svg xmlns="http://www.w3.org/2000/svg" width="990" height="396" viewBox="0 0 990 396">',
         '<rect width="990" height="396" rx="14" fill="#F3F7FA"/>',
         '<g font-family="Arial,Microsoft YaHei,Noto Sans CJK SC,sans-serif" fill="#102F47">']
    def label(x,y,text,size=15,align='start'):
        s.append(f'<text x="{x}" y="{y}" font-size="{size}" text-anchor="{align}">{text}</text>')
    def line(x,y,u,v,color='#D2DFE6',width=1):
        s.append(f'<path d="M{x} {y} L{u} {v}" stroke="{color}" stroke-width="{width}" />')
    label(30,42,'纽约上午量价背离   /   四个区间都跨过零',24)
    label(30,73,'2025-12-18 至 2026-12-17   ·   点为每次提醒的均值，横线为 98.75% 配对日块区间，单位为基点。')
    x = lambda v:430+float(v)*8
    for tick in range(-30,41,10):
        line(x(tick),109,x(tick),316,'#556B7D' if tick==0 else '#D2DFE6',2 if tick==0 else 1)
        label(x(tick),339,tick,14,'middle')
    label(786,107,'均值       [ 下界, 上界 ]',14)
    for j,(k,metric) in enumerate([('bn','net'),('okx','net'),('bn','gain'),('okx','gain')]):
        r = data[k]
        lo,hi,mean = [float(r[metric+suffix]) for suffix in ['_low','_high','_bp']]
        y = 135+47*j+14*(j//2)
        c = '#007267' if k=='bn' else '#2956A2'
        label(30,y+5,('币安' if k=='bn' else 'OKX')+('   费滑后' if metric=='net' else '   对照增量'),16)
        line(x(lo),y,x(hi),y,c,4)
        for z in [lo,hi]:
            line(x(z),y-7,x(z),y+7,c,2)
        s.append(f'<circle cx="{x(mean)}" cy="{y}" r="7" fill="{c}" stroke="white" stroke-width="2"/>')
        label(782,y+5,f'{mean:+.2f}    [ {lo:+.2f}, {hi:+.2f} ]')
    label(30,376,'对照按纽约时刻、方向和涨跌幅分层，保持相同的模拟参与次数。图中各组均已扣除单边 5 bp 手续费和 2 bp 滑点。',14)
    s.append('</g></svg>')
    (dest/'uncertainty.svg').write_text('\n'.join(s)+'\n')


def build(dest):
    dest.mkdir(exist_ok=True,parents=True)
    assert not any((dest/n).exists() for n in ('BTC-W13.xlsx','uncertainty.svg'))
    graphic(dest)
    w = xlsxwriter.Workbook(dest/'BTC-W13.xlsx',{'strings_to_urls':False,'strings_to_formulas':False})
    w.set_properties(dict(title='W13 · 纽约时段的量价背离',created=datetime(2026,12,18)))
    fmt = lambda **kw:w.add_format(dict(font_name='Microsoft YaHei',font_size=10,valign='vcenter',**kw))
    title = fmt(bg_color='#132F47',font_color='white',indent=1,bold=True)
    note = fmt(bg_color='#E1EDF3',font_color='#173754',indent=1,text_wrap=True)
    head = fmt(bg_color='#006960',font_color='white',align='center',bold=True)
    types = dict(t='General',n='#,##0',p='0.00%',b='0.00;[Red](0.00);0.00')
    styles = {(j,k):fmt(bg_color=color,num_format=v,indent=1) for k,v in types.items()
              for j,color in enumerate(['#FFFFFF','#F1F6FA'])}
    labels = dict(bn='币安',okx='OKX',early='较早段',recent='最近一年',lab90='末90天',
                  Price='价格对照',Absorb='背离候选',Agree='同向诊断',Flip='反向诊断',
                  first_only='仅币安',second_only='仅OKX',same='同向',neither='均观望',opposite='反向',
                  aligned='量价同向',divergence='量价背离',inside_cost='幅度不足',no_flow='量缺失',
                  no_price='价格不可用',neutral='净量为零',hit='命中',after_start='已启动',
                  no_event='无合格事件',opposite_window='方向相反')
    base = 'venue 交易所 t,period 样本 t,lag_min 输入滞后分 n,'
    def table(name,hint,file,fields,keep=lambda r:True):
        sheet = w.add_worksheet(name)
        sheet.freeze_panes(4,3)
        sheet.set_zoom(90)
        sheet.hide_gridlines(2)
        sheet.set_default_row(20)
        sheet.set_row(0,31)
        sheet.set_row(1,38)
        cols = [x.split() for x in fields.split(',')]
        last = min(len(cols)-1,7)
        sheet.merge_range(0,0,0,last,'W13-NY-01    /    '+name,title)
        sheet.merge_range(1,0,1,last,hint,note)
        for j,(key,label,typ) in enumerate(cols):
            sheet.set_column(j,j,25 if key in ('utc','mark_source') else 16)
            sheet.write(3,j,label,head)
        for i,r in enumerate(filter(keep,records(file)),4):
            for j,(key,_,typ) in enumerate(cols):
                v = r[key]
                value = None if v=='' else labels.get(v,v) if typ=='t' else float(v)
                sheet.write(i,j,value,styles[i%2,typ])
        sheet.autofilter(3,0,i,len(cols)-1)
        sheet.set_landscape()
        sheet.fit_to_pages(1,0)
        sheet.repeat_rows(0,3)
    table('配对检验','主检验只看最近一年、输入滞后 5 分钟。两项区间均跨零。其他时段与滞后只作诊断。所有均值及区间以基点计。',
          'results/tests.csv',base+'price_n 价格组笔数 n,absorb_n 背离笔数 n,matched_bp 等量对照 b,net_bp 候选净值 b,net_low 净下界 b,net_high 净上界 b,gain_bp 配对增量 b,gain_low 增量下界 b,gain_high 增量上界 b')
    table('方向与异动','方向 1 多、−1 空、0 合计。每边费用 5 bp 和滑点 2 bp，等待五分钟。含资金费列若有未知费用即留空。',
          'results/summary.csv',base+'method 模型 t,side 方向 n,sent 提醒 n,priced 可计价 n,accuracy 进场正确率 p,signal_accuracy 发出正确率 p,gross_bp 毛均值 b,net_bp 净均值 b,positive 净正比例 p,ex_best_bp 去最佳 b,funding_unknown 未知资金费 n,funded_bp 含资金费 b,events 事件 n,hits 命中 n,early 提前 n,recall 捕捉率 p,false_rate 误报率 p,miss_rate 漏报率 p')
    table('同一时点换场','两所 522 个观察时点。方向 0 为观望。换场只保留原信号的时刻和方向，用另一所行情复核。下列均值单位为基点。',
          'diagnosis/paired.csv','utc 决策UTC t,venues 关系 t,bn5 币安方向 n,okx5 OKX方向 n,bn10 币安滞后10分 n,okx10 OKX滞后10分 n,bn_on_bn 币安本所 b,bn_on_okx 币安换场 b,okx_on_okx OKX本所 b,okx_on_bn OKX换场 b')
    table('候选逐笔','仅保留背离候选。方向 1 多、−1 空。前一小时涨跌按基点，净主动量按 BTC。费用空白代表缺测。不同滞后及 90 天样本不能相加。',
          'results/alerts.csv.gz',base+'utc 发出UTC t,side 方向 n,ret_bp 前一小时 b,cvd_btc 净主动量 b,entry 进入价 b,finish 退出价 b,net_bp 净值bp b,funding_bp 资金贡献bp b,result 事件结果 t',lambda r:r['method']=='Absorb')
    table('所有观察时点','按纽约工作日 09:15 和 10:15 评估。方向 0 为观望。OI 为空表示缺测或超出已核验历史。',
          'results/slots.csv.gz',base+'utc 决策UTC t,hour 纽约小时 n,reason 判断 t,ret_bp 前一小时bp b,cvd_btc 净主动量BTC b,oi_change 四小时OI变化 p,Price 价格对照 n,Absorb 背离候选 n')
    table('成本延迟','输入滞后与入场等待独立变化。每边成本与净值均以基点计。',
          'results/stress.csv',base+'method 模型 t,side 方向 n,delay 等待分钟 n,fee 手续费 b,slip 滑点 b,priced 可计价 n,net_bp 平均净值 b')
    w.close()


if __name__=='__main__':
    build(Path(sys.argv[1]))
