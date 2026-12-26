"""Publish a compact, formula-free Chinese review exported from the immutable files."""
from datetime import datetime
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import xlsxwriter
from openpyxl import load_workbook

BASE = Path(__file__).resolve().parents[1]
TEAL,DARK,BLUE,RED = '#006F68','#102A3C','#385B78','#94421B'


def read(path):
    return pd.read_csv(BASE/path)


def ledger():
    data = read('depth/locked/calls.csv.gz').query('G_act==1').copy()
    a = read('depth/inputs/availability.csv.gz')
    b = read('delivery/selection.csv')
    individual = read('delivery/screen_results/individual.csv')
    prices = read('observed/outcomes.csv.gz')
    y = prices.query('lag==2')
    z = data.merge(a,on='t',validate='1:1').merge(b,on='t',how='left',validate='1:1')
    z = z.merge(individual,on='t',how='left',validate='1:1').merge(y,on='t',validate='1:1',
                                      suffixes=('','_outcome'))
    for lag in (1,5):
        cols = ['entry','end','valid']
        y = prices[prices.lag==lag][['t',*cols]].rename(columns={c:c+str(lag) for c in cols})
        z = z.merge(y,on='t',validate='1:1')
        assert z['valid'+str(lag)].sum()==980
    assert len(z)==980 and z.valid.sum()==980 and z.available.sum()==927
    assert np.all(z.screen.fillna(-1)==z.kept.fillna(-1))
    z['correctG'] = (np.sign(z.G)*(z.end-z.entry)>0).astype(int)
    assert z.correctG.sum()==560
    z['month'] = pd.to_datetime(z.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    z['stamp'] = pd.to_datetime(z.t,unit='ms',utc=True).dt.strftime('%Y-%m-%d %H:%M')
    z['bj'] = pd.to_datetime(z.t,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%Y-%m-%d %H:%M')
    z['status'] = np.select([z.available==0,z.screen==1],['无配对','保留'],default='筛去')
    z['note'] = np.select([(z.current!='ready')&(z.previous!='ready'),z.current!='ready',
            z.previous!='ready',z.n<40,z.screen==1,z.unanimous==0],
           ['两日盘口不足','当日盘口不足','前日盘口不足','不足40条，保留','历史排名通过',
            '方向分歧且排名低'],default='方向一致但排名低')
    return z


def rows():
    z = ledger()
    monthly = read('delivery/screen_results/monthly.csv').query('rule=="screen"')
    mrows = []
    for row in monthly.itertuples():
        u = z[z.month==row.month]
        v = u[u.screen==1]
        assert len(v)==row.n and v.hit2.sum()==row.hit2
        yes = '是' if row.n>=20 and 10*row.hit2>=7*row.n else '否'
        mrows.append([row.month,row.n,row.hit2,row.hit2/row.n,row.hit5/row.n,row.both/row.n,
                 row.long,row.short,yes,len(u),int(u.available.sum()),int((u.screen==0).sum()),
                 int(row.early),v.net_bp.mean()])
    yield ('逐月','同一规则的 36 个完整月','UTC 月度，按信号发出时点归月。两项均达标指当月至少 20 条、2 分钟方向至少 70%。',
           ['月份','保留数','判对数','2 分钟正确率','5 分钟正确率','两次都对','看多','看空','两项均达标',
            '原始提醒','可比较','筛去','提前且对','平均净基点'],
           ['t','i','i','p','p','p','i','i','t','i','i','i','i','f'],
           [14,12,12,20,20,16,10,10,18,15,13,12,16,18],mrows,1)
    signals = []
    def fmt(v):
        return '多' if v>0 else ('空' if v<0 else None)
    for r in z.itertuples():
        signals.append([r.stamp,r.status,r.note,fmt(r.D),r.hit2,r.hit5,r.both,r.early_both,r.net_bp,
                     r.entry/100,r.end/100,fmt(r.G),r.correctG,fmt(r.B0),fmt(r.Y),r.bj,
                     r.hit1,r.stress_bp,r.n,r.at_most,r.unanimous,
                     r.entry5/100,r.end5/100,r.entry1/100,r.end1/100])
    yield ('原始980条','逐条查看保留、筛去与数据缺失',
           '按 UTC 时间排序。1 表示对，0 表示未对。除原 G 列外，方向与费用均按当天盘口 D 计算。无配对处留空。',
           ['判断时间 UTC','处理','原因','D方向','2分对','5分对','均对','均提前且对','净基点','收到价 T+2','终价 T+32',
            'G方向','G 2分对','B0方向','Y方向','判断时间 北京','1分对','压力净基点','回看条数','不高于当前','方向一致',
            '收到价 T+5','终价 T+35','收到价 T+1','终价 T+31'],
           ['t','t','t','t','i','i','i','i','f','q','q','t','i','t','t','t','i','f','i','i','i','q','q','q','q'],
           [24,12,26,11,11,11,10,17,14,17,17,11,13,12,11,24,11,17,14,16,15,17,17,17,17],signals,2)
    summary = read('delivery/screen_results/summary.csv')
    keys = {'all':'筛选前 D','screen':'四模型筛选','excluded':'筛去的 D','single':'仅 D 分数','unanimous':'仅要求同向',
            'same_G':'保留时点 G','same_B0':'保留时点 B0','same_Y':'保留时点 Y'}
    sides = {'all':'全部','long':'多','short':'空'}
    srows = [[keys[r.rule],sides[r.side],r.lag,r.n,r.good,r.acc,r.both,r.early,r.early_both,
                  r.gross_bp,r.paid_bp,r.net_bp,r.stress_bp,r.positive_net] for r in summary.itertuples()]
    yield ('分侧与延迟','延迟变化会改变哪些结果',
           '每次从模拟收到时起看 30 分钟。均对和均提前且对固定检查延迟 2 分钟与 5 分钟，跨行不要相加。',
           ['方法','方向','延迟分','提醒数','正确数','正确率','均对','提前且对','均提前且对','毛基点','资金费基点',
            '净基点','压力净基点','净正数'],['t','t','i','i','i','p','i','i','i','f','f','f','f','i'],
           [22,11,12,13,13,14,12,15,17,15,17,15,17,13],srows,1)
    depth = read('depth/results/summary.csv')
    clocks = {'G_full':'原时点全部','G_fixed':'共同配对','G_missing':'无盘口配对','eligible':'全部可用时点',
              'D_own':'D 自选','B0_own':'B0 自选','Y_own':'Y 自选'}
    drows = [[clocks[r.clock],r.key,sides[r.side],r.lag,r.n,r.correct,r.acc,r.both,r.early,r.gross_bp,
              r.funding_bp,r.net_bp,r.stress_bp] for r in depth.itertuples()]
    yield ('盘口对照','固定时点与各模型自选时点分开看',
           'G 是原共用模型。D 加当天盘口，Y 加昨天盘口，B0 不加盘口。D、Y、B0 训练期相同，G 使用更长的原训练期。',
           ['时点','模型','方向','延迟分','样本数','判对数','正确率','均对','提前且对','毛基点','资金费基点',
            '净基点','压力净基点'],['t','t','t','i','i','i','p','i','i','f','f','f','f'],
           [22,11,11,12,13,13,14,12,16,15,18,15,18],drows,1)
    waves = read('delivery/screen_results/recall.csv')
    wrows = [[keys[r.rule],sides[r.side],r.lag,r.n,r.aligned,r.opposite,r.no_alert,r.aligned/r.n]
             for r in waves.itertuples()]
    yield ('波段漏报','以独立规则识别的波段为分母',
           '距波段首触 5 至 30 分钟收到才计入。方向列是市场方向。每个波段只计一次，三种延迟不能相加。',
           ['方法','波段方向','延迟分','波段数','预警同向','预警反向','无提醒','同向覆盖率'],
           ['t','t','i','i','i','i','i','p'],[22,14,14,14,16,16,16,18],wrows,1)
    cap = read('delivery/results/ceilings.csv')
    methods = {'G':'原 G','D':'当日 D','Y':'前日 Y','B0':'无盘口 B0','pair':'B0 与 D 任选',
               'four':'四者中任选','any':'任意定方向'}
    measure = {'lag2':'只看 2 分钟','lag5':'只看 5 分钟','both':'2、5 分均对','every':'1 至 5 分全对'}
    cal = {'original':'原 G 全部','paired':'共同配对','depth':'D 自选'}
    brows = [[cal[r.clock],methods[r.method],measure[r.measure],r.n,r.possible,r.rate,r.best,r.max_rate,
              r.gap,r.monthly_cap_70] for r in cap.itertuples()]
    yield ('理论上限','事后看清全部结果才能计算的上限',
           '不代表实际准确率。每条只用一个方向。留 720 条达到 70% 需判对 504 条。最后一列是 70% 对应的最大月均量。',
           ['原时点','允许的方向','条件','原数量','最多正确数','全留上限','留720最多对','留720上限','还差几条','月均上限'],
           ['t','t','t','i','i','p','i','p','i','f'],[18,21,21,14,17,16,19,18,15,16],brows,1)


def make(path):
    book = xlsxwriter.Workbook(path,{'strings_to_urls':False,'strings_to_formulas':False})
    book.set_properties({'title':'BTC 永续模拟研究 · RG03','author':'BTC Research',
                         'created':datetime(2026,12,26),'comments':'Historical research only'})
    def style(**props):
        return book.add_format(dict(font_name='Microsoft YaHei',font_size=11,valign='vcenter',**props))
    title = style(bold=True,bg_color=DARK,font_color='#FFFFFF',indent=1)
    caption = style(bg_color='#ECF4F5',font_color=BLUE,indent=1,text_wrap=True)
    header = style(bg_color=TEAL,font_color='white',bold=True,align='center',text_wrap=True)
    h1 = style(font_color=DARK,bold=True,bg_color='#DAE8EA',align='center')
    note = style(font_color=BLUE,text_wrap=True,indent=1)
    focus = style(font_color=TEAL,bg_color='#E3F3EB',bold=True)
    warn = style(font_color=RED,bg_color='#FFF1E6')
    form = {}
    for parity in [0,1]:
        for mark,fmt in [('t','General'),('i','#,##0'),('q','#,##0.00'),('f','0.00;[Red]-0.00;0.00'),('p','0.00%')]:
            form[parity,mark] = style(align='center',font_color=DARK,
                    bg_color=('#F1F6F8' if parity else '#FFFFFF'),num_format=fmt)
    intro = book.add_worksheet('阅读指引')
    intro.hide_gridlines(2)
    intro.set_tab_color(DARK)
    intro.set_column(0,5,17)
    intro.set_row(0,40)
    intro.merge_range(0,0,0,5,'BTCUSDT 永续  /  方向与送达延迟  /  币安历史模拟',title)
    intro.merge_range(1,0,1,5,'2023 年 12 月至 2026 年 11 月，按 UTC 自然月统计。仅限研究，无实盘和真实通知。',caption)
    intro.set_row(1,36)
    for j,name in enumerate(['延迟 2 分钟','提醒数','正确数','方向准确率','2、5分均对','平均净基点']):
        intro.write(3,j,name,header)
    intro.set_row(3,27)
    x = read('delivery/screen_results/summary.csv').query('rule=="screen" and lag==2')
    for n,r in enumerate(x.itertuples()):
        values = [{'all':'全部','long':'看多','short':'看空'}[r.side],r.n,r.good,r.acc,r.both,r.net_bp]
        for j,v in enumerate(values):
            intro.write(n+4,j,v,form[n%2,'tiipif'[j]])
        intro.set_row(n+4,27)
    intro.set_row(8,30)
    intro.merge_range(8,0,8,5,'本轮仅留作研究。月均 20.47 条，方向准确率未达到 70%。',title)
    lines = [
        ('读表顺序','先看逐月，再用原始 980 条中的“处理”和“原因”筛选。“原始”是 G 的模拟时点。保留组与筛去组的方向均跟随 D。'),
        ('三个分母','G 原有 980 条。盘口当日与前日都合格的有 927 条。根据历史排名再去掉 190 条，剩 737 条。没有盘口配对的 53 条保留原 G 的方向和表现。'),
        ('判断口径','以判断时点 T 加模拟延迟后的分钟开盘价为起点，比较 30 分钟后开盘价。涨判多对，跌判空对，平价和无价记未对。'),
        ('筛选方法','按当时已知的四模型最低同向排名，与前 120 天提醒比较，尝试保留约八成。历史不足 40 条时直接保留。四模型共用输入，不能当作四份独立证据。'),
        ('提前与漏报','提前要求收到提醒前未触及 20 基点，收到后第 5 至 29 分钟首次触及同向 20 基点且终点仍同向。独立波段另要求终点达 20 基点，并按首触去重 60 分钟。'),
        ('成本与净幅','每端按成交金额扣 7 基点，压力情形扣 15 基点，另计归档资金费及标记价。1 基点为 0.01%。模拟 30 分钟终点只用于统一核算。'),
        ('目标与限制','月均 20 条与每月都达 20 条不同。若要求每月至少 20 条且准确率至少 70%，本期只有 2024 年 6 月完成。历史区间经过反复研究。'),
        ('理论上限','事后假定能识别每个结果，估计现有时点最多可达到什么水平。只用于判断可行性，不可用于当时筛选。')]
    for j,(key,desc) in enumerate(lines,9):
        intro.write(j,0,key,h1)
        intro.merge_range(j,1,j,5,desc,note)
        intro.set_row(j,57)
    intro.merge_range(18,0,18,5,'数据与代码   ·   sin199/btc-v18   ·   research/direction-regimes-0c368e6',caption)
    intro.set_row(18,28)
    intro.set_paper(9)
    intro.fit_to_pages(1,1)
    for name,banner,desc,columns,formatting,widths,records,frozen in rows():
        sheet = book.add_worksheet(name)
        sheet.hide_gridlines(2)
        sheet.set_tab_color(TEAL if name in ('逐月','原始980条') else BLUE)
        sheet.set_zoom(90)
        end = len(columns)-1
        assert len(columns)==len(formatting)==len(widths)
        sheet.merge_range(0,0,0,end,banner,title)
        sheet.merge_range(1,0,1,end,desc,caption)
        sheet.set_row(0,35)
        sheet.set_row(1,36)
        sheet.set_row(2,32)
        for j,(col,width) in enumerate(zip(columns,widths)):
            sheet.set_column(j,j,width)
            sheet.write(2,j,col,header)
        for i,record in enumerate(records,3):
            assert len(record)==len(columns)
            sheet.set_row(i,21)
            for j,v in enumerate(record):
                v = None if pd.isna(v) else (v.item() if isinstance(v,np.generic) else v)
                sheet.write(i,j,v,form[(i+1)%2,formatting[j]])
        sheet.freeze_panes(3,frozen)
        sheet.autofilter(2,0,len(records)+2,end)
        if name in ('逐月','原始980条'):
            for col,word,fmt in ([(8,'是',focus)] if name=='逐月' else [(1,'保留',focus),(1,'无配对',warn)]):
                sheet.conditional_format(3,col,len(records)+2,col,{'type':'text','criteria':'containing',
                                                                'value':word,'format':fmt})
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1,1 if name=='逐月' else 0)
        sheet.repeat_rows(0,2)
    book.close()


def check(path):
    wb = load_workbook(path,read_only=True,data_only=True)
    raw = list(wb['原始980条'].values)[3:]
    assert len(raw)==980 and len({r[0] for r in raw})==980
    assert sum(r[12] for r in raw)==560
    assert sum(r[1]=='无配对' for r in raw)==53
    assert sum(r[1]=='筛去' for r in raw)==190
    kept = [r for r in raw if r[1]=='保留']
    assert len(kept)==737 and sum(r[4] for r in kept)==425 and sum(r[5] for r in kept)==427
    assert sum(r[6] for r in kept)==364 and sum(r[7] for r in kept)==92
    for i,j,k in [(9,10,4),(21,22,5),(23,24,16)]:
        assert all(int((r[j]-r[i])*(1 if r[3]=='多' else -1)>0)==r[k]
                   for r in raw if r[1]!='无配对')
    assert sum(r[16] for r in kept)==436
    assert all(r[6]==r[4]*r[5] for r in raw if r[1]!='无配对')
    assert sum(r[4] for r in kept if r[3]=='多')==213
    assert sum(r[4] for r in kept if r[3]=='空')==212
    monthly = list(wb['逐月'].values)[3:]
    assert len(monthly)==36 and sum(r[1] for r in monthly)==737
    assert [r[0] for r in monthly if r[8]=='是']==['2024-06']
    assert all(len([v for v in kept if v[0].startswith(row[0])])==row[1] for row in monthly)
    for name,_,_,_,_,_,data,_ in rows():
        assert wb[name].max_row==len(data)+3
    print('validated',wb.sheetnames,len(raw),'original',len(kept),'retained')
    wb.close()


if __name__=='__main__':
    assert __debug__
    destination = Path(sys.argv[1])
    make(destination)
    check(destination)
