"""Chinese review workbook. Only reads frozen CSV output."""
import csv
from datetime import datetime,timezone,timedelta
import gzip
from pathlib import Path
import sys
from functools import lru_cache
import openpyxl
import xlsxwriter

ROOT = Path(__file__).resolve().parent
VENUE = {'bn':'币安','okx':'OKX'}
SOURCE = {'legacy':'V15 原版','refit':'滚动重训'}
SIDE = {-1:'空',0:'观望',1:'多'}
REGIME = dict(range='震荡',aligned='顺势',opposed='逆势')
GROUP = dict(**REGIME,full='全部',long='多',short='空',separate='去重叠',
             month1='前 30 天',month2='中 30 天',month3='末 30 天')
KEYS = [(k,t) for t in SOURCE for k in VENUE]


def rows(name,folder='results'):
    with (ROOT/folder/(name+'.csv')).open() as f:
        return list(csv.DictReader(f))


def identity(k,t):
    return [VENUE[k],SOURCE[t]]


def pick(table,k,t,**conditions):
    a, = [r for r in table if r['venue']==k and r['track']==t
          and all(r[col]==v for col,v in conditions.items())]
    return a


def nums(r,*fields):
    return [float(r[f]) if r[f] else None for f in fields]


def build(path):
    wb = xlsxwriter.Workbook(path)
    wb.set_properties(dict(title='V22 第四轮 · 看对以后还能走多久',author='BTC 共享研究',
                           created=datetime(2026,12,19)))
    navy,green,blue,grey = '#132F46','#006B62','#22577A','#455F70'
    def fmt(**kw):
        return wb.add_format(dict(font_name='Microsoft YaHei',font_size=11,
                                  valign='vcenter',**kw))
    title = fmt(bg_color=navy,font_color='white',bold=True,indent=1)
    title.set_font_size(16)
    note = fmt(bg_color='#E8F3F4',font_color=navy,indent=1,text_wrap=True)
    head = fmt(bg_color=green,font_color='white',align='center',bold=True,text_wrap=True)
    bar = fmt(bg_color=blue,font_color='white',bold=True,indent=1)
    formats = {'p':'0.0%','i':'#,##0','b':'+0.00;-0.00;0.00','d':'0.00000;-0.00000;0.00000',
               't':'yyyy-mm-dd hh:mm','s':'General'}
    @lru_cache(None)
    def body(spec,odd):
        return fmt(bg_color='#EFF4F8' if odd else '#FFFFFF',font_color=navy if not odd else grey,
                   align='center',num_format=formats[spec])
    sheets = {}
    def put(ws,line,record,types):
        assert len(record)==len(types)
        for j,(v,kind) in enumerate(zip(record,types)):
            ws.write(line,j,v,body(kind,line%2))
        ws.set_row(line,23)
    def sheet(name,heading,desc,widths,freeze=2):
        ws = wb.add_worksheet(name)
        ws.hide_gridlines(2)
        ws.set_tab_color(green if name in ['先看这里','逐条回放'] else blue)
        ws.set_zoom(90)
        ws.set_landscape()
        ws.fit_to_pages(1,0)
        ws.set_margins(.28,.28,.45,.45)
        ws.set_footer('&LV22  /  04     历史模拟&R&P  /  &N')
        ws.repeat_rows(0,2)
        for j,width in enumerate(widths):
            ws.set_column(j,j,width)
        end = min(len(widths),9)-1
        ws.merge_range(0,0,0,end,heading,title)
        ws.set_row(0,39)
        ws.merge_range(1,0,1,end,desc,note)
        ws.set_row(1,44)
        ws.freeze_panes(3,freeze)
        return ws
    def grid(name,heading,desc,widths,fields,types,data,freeze=2):
        assert len(widths)==len(fields)==len(types)
        ws = sheet(name,heading,desc,widths,freeze)
        ws.write_row(2,0,fields,head)
        ws.set_row(2,34)
        for n,record in enumerate(data,3):
            put(ws,n,record,types)
        ws.autofilter(2,0,n,len(fields)-1)
        sheets[name] = n+1
        return ws
    def line(ws,j,txt,style=bar,h=28):
        ws.merge_range(j,0,j,8,txt,style)
        ws.set_row(j,h)

    direction = rows('direction')
    a = sheet('先看这里','V22   /   半小时看对了，下一段还会继续吗？',
        '2026 年 9 月 17 日至 12 月 15 日（UTC）   ·   BTC 永续历史回放   ·   每所独立统计   ·   无实盘交易',
        [13,16,12,14,14,14,15,15,15],0)
    a.freeze_panes(2,0)
    a.write_row(2,0,['交易所','信号来源','总条数','30 分钟对','45 分钟对','60 分钟对','三个都对','三个都错','有对有错'],head)
    a.set_row(2,29)
    for j,(k,t) in enumerate(KEYS):
        r = pick(direction,k,t,group='full',rule='all')
        n = int(r['n'])
        rates = [v/n for v in nums(r,'n30','n45','n60','persistent','never')]
        put(a,3+j,identity(k,t)+[n,*rates,1-sum(rates[-2:])],'ssipppppp')
    line(a,8,'只看前 30 分钟判断正确的那部分。下表把两种容易混淆的结果分开。')
    a.write_row(9,0,['交易所','信号来源','前段对','一小时仍对','仍对比例','后段同向','延续比例','丢掉优势','丢失比例'],head)
    a.set_row(9,29)
    for j,(k,t) in enumerate(KEYS):
        r = pick(direction,k,t,group='full',rule='all')
        n,end,second = nums(r,'n30','kept_at60','continued')
        put(a,10+j,identity(k,t)+[n,end,end/n,second,second/n,n-end,1-end/n],'ssiipipip')
    line(a,15,'怎么读这张表')
    for j,msg in enumerate([
        '例子   |   提示做多，基准价 100，半小时到 102，一小时回到 101。一小时仍算对，后半小时却走低了。',
        '时钟   |   信号出现后等一分钟开始算。前段结束与后段起点在同一时刻，分别用上一分钟收盘和下一分钟开盘。',
        '判断   |   两项主检验都未通过。V22 暂不筛掉原方向，也不把前半小时的优势当成后半小时的预测。',
        '风险   |   五分钟后的高风险标记对应更高的触线比例。换起算价会改变正确率，详见「风险复核」。',
        '限制   |   原版 V15 的训练截止无法核实。滚动重训是独立实现。两套都在反复研究过的历史上回放，没有前瞻成绩。',
        '核查   |   「逐条回放」保留原方向及模拟观望项。看分组用「按行情看」，看费用用「延迟与费用」。']):
        line(a,16+j,msg,note,34)
    sheets['先看这里']=22
    ds = []
    for k,t in KEYS:
        for group,label in GROUP.items():
            for rule,mode in [('all','原始全体'),('retained','筛后保留'),('watch','筛掉观望')]:
                r = pick(direction,k,t,group=group,rule=rule)
                n = int(r['n'])
                vals = nums(r,'n30','n45','n60','persistent','never','new_leg')
                ds.append(identity(k,t)+[label,mode,n]+[v/n if n else None for v in vals])
    grid('按行情看','01    /    从多空、行情和时间段看方向',
         '信号发出后等一分钟开始，按 30、45、60 分钟三个收盘价判定。平价不算对。去重叠组按时间保留间隔至少 65 分钟的原信号。',
         [13,16,15,16,11,14,14,14,15,15,16],
         ['交易所','信号来源','分组','范围','条数','30 分钟','45 分钟','60 分钟','三个都对','三个都错','后段同向'],
         'ssssipppppp',ds)
    ds = []
    for k,t in KEYS:
        for rule,label in [('initial30','首次 30 分钟'),('initial45','首次 45 分钟'),
                           ('initial60','首次 60 分钟'),('later','后半小时')]:
            r = pick(rows('filter'),k,t,group='full',rule=rule)
            ds.append(identity(k,t)+[label]+nums(r,'total','kept','coverage','raw','accuracy',
                                                'right','wrong','removed_right','removed_wrong'))
    grid('筛选代价','02    /    变成观望后，删对了多少条？',
         '筛掉对的指原方向本会正确，筛掉错的指本会错误。后半小时只看 T+30 当时可用的资料，等一分钟后另算 30 分钟。',
         [13,16,19,11,11,13,14,14,14,14,15,15],
         ['交易所','信号来源','目标','总条数','保留','覆盖率','全体正确率','保留正确率','保留对的','保留错的','筛掉对的','筛掉错的'],
         'sssiipppiiii',ds)
    ds = []
    for k,t in KEYS:
        for flag,name in [('True','高风险'),('False','其余有效')]:
            r = pick(rows('decomposition','follow'),k,t,risk=flag)
            z = pick(rows('review'),k,t,group='risk' if flag=='True' else 'ordinary')
            n,u,v,w = nums(r,'n','original','same_end','fresh')
            ds.append(identity(k,t)+[name,n,float(z['failure']),u,u/n,v,v/n,w,w/n,float(r['avg_shift'])])
    grid('风险复核','03    /    高风险记录换了起点，答案也变了',
         '仅统计五分钟后仍有效的原信号。① 原起点算 30 分钟。② 起点后移五分钟，终点不动。③ 从新起点算满 30 分钟。② 只用于解释差异。',
         [13,16,15,11,13,13,14,13,14,13,14,17],
         ['交易所','信号来源','风险','条数','触线率','① 正确','① 比例','② 正确','② 比例','③ 正确','③ 比例','起点顺向变化\n基点'],
         'sssipipipipb',ds)
    ds = []
    kinds = dict(all='原始全体',kept='筛后保留',review_all='五分钟后全体',
                 passed='五分钟后通过',second_all='后段全体',second_kept='后段保留')
    for r in rows('costs'):
        if r['side']!='0':
            continue
        ds.append(identity(r['venue'],r['track'])+[kinds[r['origin']]]+
                  nums(r,'wait','h','n')+[int(r['right'])/int(r['n'])]+
                  nums(r,'mean_bp','funding','net_bp','after_stress','positive'))
    grid('延迟与费用','04    /    保持完整时长，比较延迟和费用',
         '每条平均基点，100 基点为 1%。每边手续费与滑点按 5 和 2 基点，压力测试用 10 和 5。净值含资金费。等待从各自判断时刻起算。',
         [13,16,19,11,11,11,13,14,13,13,14,15],
         ['交易所','信号来源','起算组','等待\n分钟','持有\n分钟','条数','方向对','毛变化','资金费','净变化','压力净变化','扣费后为正'],
         'sssiiipbbbbp',ds)
    ds = []
    for r in rows('events'):
        ds.append(identity(r['venue'],r['track'])+['全部' if r['rule']=='all' else '筛后',
            {'0':'双向','1':'多','-1':'空'}[r['side']]]+nums(r,'events','signals','hits','missed',
                'unmatched','capture','miss','false_share'))
    grid('大行情','05    /    提前命中的一小时异动',
         '按原 W09 的 1% 异动定义和提前量一对一匹配。未匹配占比的分母是发出的信号，漏报率的分母是异动。未匹配的信号也可能方向正确。',
         [13,16,13,12,12,12,12,12,13,13,13,17],
         ['交易所','信号来源','范围','方向','异动数','信号数','命中','漏报','未匹配','捕捉率','漏报率','未匹配占比'],
         'ssssiiiiippp',ds)
    ds = []
    for r in rows('score'):
        if r['test'] in ['A','B']:
            ds.append(identity(r['venue'],r['track'])+
                      ['首次预测三个都对' if r['test']=='A' else '预测后半小时同向']+
                      nums(r,'n','reference','model','gain','lo','hi')+
                      ['通过' if float(r['lo'])>0 else '未通过'])
    grid('主检验','06    /    增加模型后，概率判断有没有更准？',
         '比较同一批记录上的概率平方误差，越低越好。增益为对照减 V22。各组 99.375% 区间下界均大于零才进入下一步。本轮两项均未通过。',
         [13,16,24,12,15,15,15,15,15,15],
         ['交易所','信号来源','检验目标','条数','对照误差','V22 误差','增益','区间下界','区间上界','本组'],
         'sssiddddds',ds)
    ds = []
    for k,t in KEYS:
        with gzip.open(ROOT/f'results/{k}-{t}.csv.gz','rt') as f:
            for r in csv.DictReader(f):
                moment = datetime.fromtimestamp(int(r['signal_ms'])/1000,
                      timezone(timedelta(hours=8))).replace(tzinfo=None)
                flag = lambda field: '对' if r[field]=='1' else '未对'
                risk = '已失效' if r['valid']=='False' else '高风险' if r['risk']=='True' else '普通'
                ds.append([moment,*identity(k,t),REGIME[r['regime']],SIDE[int(r['side'])],
                    SIDE[int(r['choice'])],flag('d30'),flag('d45'),flag('d60'),risk,
                    '通过' if r['passed']=='True' else '未通过',
                    '—' if not r['lost'] else '是' if r['lost']=='1' else '否',
                    SIDE[int(r['later'])],'同向' if r['second']=='1' else '未同向',
                    *nums(r,'p30','p60','p_second','i')])
    ds.sort(key=lambda r:r[:3],reverse=True)
    grid('逐条回放','07    /    逐条检查所有原始方向，包括 V22 模拟观望项',
         '按北京时间倒序。30、45、60 分钟的对错始终按原方向。复核在五分钟后出现，后段判断在半小时后出现。各分数是研究模型估计值。',
         [24,13,15,12,13,14,13,13,13,15,15,14,15,15,14,14,15,13],
         ['北京时间','交易所','信号来源','市场','原方向','V22 首次','30 分钟','45 分钟','60 分钟','复核风险','复核方向',
          '随后触线','后段判断','后段实际','30 分数','60 分数','后段分数','原序号'],
         't'+'s'*13+'pppi',ds,3)
    wb.close()
    # Read back every value and check chronology and summary arithmetic.
    book = openpyxl.load_workbook(path,read_only=True,data_only=True)
    assert len(book.sheetnames)==len(sheets)==8
    for name,size in sheets.items():
        w = book[name]
        assert w.max_row==size and all(c.data_type!='e' for line in w for c in line)
    ledger = list(book['逐条回放'].values)[3:]
    assert len(ledger)==2696 and all(u[0]>=v[0] for u,v in zip(ledger,ledger[1:]))
    summary = list(book['先看这里'].values)
    for j,(k,t) in enumerate(KEYS):
        block = [r for r in ledger if list(r[1:3])==identity(k,t)]
        n = len(block)
        assert n==summary[3+j][2]
        for pos in [6,7,8]:
            assert abs(sum(r[pos]=='对' for r in block)/n-summary[3+j][pos-3])<1e-12
        first = [r for r in block if r[6]=='对']
        assert len(first)==summary[j+10][2]
        assert sum(r[8]=='对' for r in first)==summary[j+10][3]
        assert sum(r[13]=='同向' for r in first)==summary[j+10][5]
    print(sheets)
    book.close()


if __name__=='__main__':
    build(sys.argv[1])
