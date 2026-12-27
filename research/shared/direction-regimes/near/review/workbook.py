"""Generate a static, formula-free Chinese evidence workbook from the published files."""
from datetime import datetime,timezone
from pathlib import Path
import sys
import pandas as pd
import xlsxwriter

HERE=Path(__file__).resolve().parents[1]
EARLY=HERE/'price'
MAIN=['P','J','Q']
LABELS={'P':'P  量价','J':'J  二次判向','Q':'Q  确认后筛选','up':'固定看多','down':'固定看空',
        'fade15':'15 分钟逆向','trend15':'15 分钟顺向','fade1':'首分钟逆向','trend1':'首分钟顺向'}
GREEN='#116D60'
NAVY='#142C40'
TEXT='#18354C'
ORANGE='#9F470A'
GRAY='#536B7C'
LIGHT='#F1F6F8'
MINT='#E1F1EC'
AMBER='#FCEEDC'
WHITE='#FFFFFF'
SHEET=['主要结论','逐月对照','逐条方向','14 次改判','启动与漏报','后半年盘口','口径与来源']


class Book:
    def __init__(self,file):
        self.w=xlsxwriter.Workbook(str(file),{'in_memory':True,'strings_to_urls':False,
                                           'strings_to_formulas':False,'strings_to_numbers':False})
        self.w.set_properties(dict(title='BTC 永续方向与送达复核',author='BTC Research',
                                 comments='Public market history only',created=datetime(2026,12,27)))
        self.fields={}
        self.title=self.style(16,True,WHITE,NAVY,'left',indent=1)
        self.note=self.style(10,False,GRAY,LIGHT,'left',indent=1)
        self.strip=self.style(11,True,WHITE,GREEN,'left',indent=1)
        self.col=self.style(10,True,WHITE,'#244960',wrap=True)
        self.orange=self.style(11,True,ORANGE,AMBER,'left',indent=1)
        self.ok=self.style(10,True,GREEN,MINT)
        self.warn=self.style(10,True,ORANGE,AMBER)

    def style(self,size,bold,fg,bg,align='center',fmt=None,wrap=False,indent=0):
        attrs=dict(font_name='Microsoft YaHei',font_size=size,bold=bold,font_color=fg,bg_color=bg,
                   align=align,valign='vcenter',text_wrap=wrap,indent=indent)
        if fmt:
            attrs['num_format']=fmt
        return self.w.add_format(attrs)

    def cell(self,kind,odd):
        k=kind,odd
        if k not in self.fields:
            style=dict(percent='0.00%',num='#,##0',bp='0.00;[Red]-0.00;0.00',
                       decimal='0.00',price='#,##0.00',time='yyyy-mm-dd hh:mm:ss').get(kind)
            self.fields[k]=self.style(10,kind=='key',GREEN if kind=='key' else TEXT,
                        WHITE if not odd else LIGHT,'left' if kind in ('left','key') else 'center',
                        style,indent=1 if kind in ('left','key') else 0)
        return self.fields[k]

    def sheet(self,index,title,desc,widths,span=None,freeze=1):
        sh=self.w.add_worksheet(SHEET[index])
        sh.set_tab_color(GREEN if index<4 else '#587992')
        sh.hide_gridlines(2)
        sh.set_landscape()
        sh.fit_to_pages(1,0)
        sh.repeat_rows(0,3)
        sh.set_footer('&L BTCUSDT    历史模拟&R &P / &N')
        sh.set_zoom(95 if len(widths)<13 else 85)
        for i,w in enumerate(widths):
            sh.set_column(i,i,w)
        span=len(widths) if span is None else span
        sh.merge_range(0,0,0,span-1,title,self.title)
        sh.set_row(0,39)
        sh.merge_range(1,0,1,span-1,desc,self.note)
        sh.set_row(1,25)
        sh.set_row(2,7)
        sh.freeze_panes(4,freeze)
        return sh

    def table(self,sh,start,headers,rows,kinds,filters=True):
        sh.write_row(start,0,headers,self.col)
        sh.set_row(start,34)
        for i,row in enumerate(rows,start+1):
            if len(row)!=len(kinds) or len(row)!=len(headers):
                raise ValueError('header mismatch')
            sh.set_row(i,22)
            for j,(value,kind) in enumerate(zip(row,kinds,strict=True)):
                fmt=self.cell(kind,i%2)
                if isinstance(value,str) and value in ('对','改对','严格提前'):
                    fmt=self.ok
                if isinstance(value,str) and value in ('错','改错','已动'):
                    fmt=self.warn
                sh.write(i,j,value,fmt)
        if filters:
            sh.autofilter(start,0,start+len(rows),len(headers)-1)


def overview(book):
    sh=book.sheet(0,'BTC 永续  |  再看一分钟能改善方向吗',
           '2023 年 12 月至 2026 年 5 月   ·   30 个月   ·   模拟 3 分钟收到，观察其后 30 分钟',
           [21,11,11,11,14,13,13,12,14,14])
    s=pd.read_csv(EARLY/'results/summary.csv')
    data=s[(s.reference=='any')&(s.lag==180)].set_index(['model','side'])
    rows=[]
    for k in MAIN+['up','down','trend15','fade15','trend1','fade1']:
        a=data.loc[k,'all']
        later=s.query("model==@k and reference=='any' and side=='all' and lag==360").iloc[0]
        long,short=data.loc[k,'long'],data.loc[k,'short']
        side=lambda r:f'{int(r.right)}/{int(r.n)}' if r.n else '—'
        rows.append([LABELS[k],a.n,a.n/30,a.right,a.rate,side(long),side(short),a.early,later.rate,a.net_bp])
    headers=['方法','条数','月均','方向对','正确率','多  对/总','空  对/总','严格提前','6 分钟\n正确率','3 分钟\n净基点']
    book.table(sh,3,headers,rows,['key','num','decimal','num','percent','text','text','num','percent','bp'],False)
    def line(r,text,fmt):
        sh.merge_range(r,0,r,9,text,fmt)
        sh.set_row(r,27)
    line(14,'三种方法均未达标。P 月均 26.23 条，方向对 52.10%。固定看多在同一批时点对 51.33%。',book.orange)
    line(16,'怎样读这份表',book.strip)
    for i,text in enumerate([
            'P 按量价判断。J 在 P 的时点加入下一分钟，14 次改向中仅 4 次改对。Q 单独筛选，发出 664 条。',
            '所有简单对照都按 P 的时间计算。无方向仍保留在原分母里。多空栏按各自实际判断分开。',
            '按 T 前收上下 20 基点检查是否提前，市场波段另外扫描。两种标准见“启动与漏报”。',
            '基点是万分之一。净基点包括每端 7 基点和实际适用资金费。固定观察期仅为历史对照。',
            '逐条表可按日期、方向和结果筛选。所有时间为 UTC，北京时间加 8 小时。没有实时数据或账户连接。']):
        line(17+i,text,book.note)
    line(23,'仅供历史研究    /    价格和成交来自 Binance Vision    /    2026-12-27 复核',book.strip)


def monthly(book):
    sh=book.sheet(1,'每月条数与方向正确率','按候选锚点的 UTC 月份归属。P 与 J 使用同一批时点。Q 有独立冷却期。',
                  [14,10,10,13,10,13,10,10,13,13,14,14,15,14])
    data=pd.read_csv(EARLY/'results/monthly.csv.gz').query("side=='all'").set_index(['month','lag','model'])
    rows=[]
    for month in sorted(data.index.get_level_values(0).unique()):
        p,j,q,u=[data.loc[month,180,k] for k in ['P','J','Q','up']]
        rows.append([month,p.n,p.right,p.rate,j.right,j.rate,q.n,q.right,q.rate,u.rate,
                    data.loc[month,360,'P'].rate,p.early,p.net_bp,'是' if p.n>=20 and p.rate>=.7 else '否'])
    book.table(sh,3,['月份','P 条数','P 对','P 正确率','J 对','J 正确率','Q 条数','Q 对','Q 正确率','固定多','P 慢档','P 严格提前','P 净基点','P 同时达标'],
               rows,['key','num','num','percent','num','percent','num','num','percent','percent','percent','num','bp','text'])
    sh.conditional_format('D5:D34',{'type':'cell','criteria':'>=','value':.70,'format':book.ok})
    sh.conditional_format('B5:B34',{'type':'cell','criteria':'<','value':20,'format':book.warn})


def signs(value):
    return '多' if value>0 else '空'


def success(value):
    return '对' if value else '错'


def utc(ms):
    return datetime.fromtimestamp(ms/1000,timezone.utc).replace(tzinfo=None)


def calls(book):
    sh=book.sheet(2,'每条模拟判断  |  792 个不重复的时点',
          '左列是锚点 T。方向与价格按 3 分钟收到计分，另列 6 分钟。空白表示这个方法没有发出提醒。',
          [24,9,9,9,9,9,9,14,16,16,16,12,14,10,10,10,16,16,15,13,15,15,14,23,23],span=10,freeze=1)
    changes=book.sheet(3,'重判的 14 次变化','比较同一锚点、同一对成交参考价下的方向。两种延迟分别判断。',
                     [24,10,10,14,14,16,16,16,16],freeze=1)
    f=pd.read_csv(EARLY/'locked/selected.csv')
    data=pd.read_csv(EARLY/'results/ledger.csv.gz').set_index(['t','lag','model'])
    q=pd.read_csv(EARLY/'market/quotes.csv.gz').set_index(['t','lag'])
    a=pd.read_csv(HERE/'arrival/results/ledger.csv.gz').query("group=='P30' and lag==180 and reserve==60").set_index('t')
    reason={'sent':'已选','touched':'已触线','disagree':'有分歧','cooldown':'冷却中'}
    state={'near':'靠近','moved':'已动','inside':'其余未动','unknown':'资料不足'}
    rows=[]
    flip=[]
    for r in f.itertuples():
        t=r.t
        before=r.P_act==1
        after=r.Q_act==1
        spare=before and r.P*r.renew<0
        p=signs(r.P) if before else ''
        j=signs(r.renew) if before else ''
        z=signs(r.P) if after else ''
        def check(k,d=180):
            return success(data.loc[(t,d,k),'right']) if (before if k!='Q' else after) else ''
        def net(k):
            return data.loc[(t,180,k),'net_bp'] if (before if k!='Q' else after) else None
        x,y=q.loc[t,180],q.loc[t,360]
        prices=[int(o)/100 for o in [x.entry,x.end,y.entry,y.end]]
        update=('改对' if check('J')=='对' else '改错') if spare else ''
        if spare:
            alt='改对' if check('J',360)=='对' else '改错'
            flip.append([utc(t),p,j,update,alt,*prices])
        early='严格提前' if before and data.loc[(t,180,'P'),'early'] else ('否' if before else '')
        rows.append([utc(t),p,check('P'),j,check('J'),z,check('Q'),update,reason[r.Q_reason],*prices[:2],
                     early,state[a.loc[t,'state']] if before else '',check('P',360),check('J',360),check('Q',360),
                     *prices[2:],net('P'),net('J'),net('Q'),int(x.pre_sec) if x.pre_sec>=0 else None,
                     '是' if x.events else '否',utc(x.entry_ms),utc(x.end_ms)])
    book.table(sh,3,['锚点 T  ·  UTC','P 向','P 对错','J 向','J 对错','Q 向','Q 对错','J 改判','Q 取舍','原档起价','原档终价',
               'P 提前','P 发出时\n余量 60 秒','P 慢档','J 慢档','Q 慢档','慢档起价','慢档终价','P 净基点','J 净基点',
               'Q 净基点','送达前首触\n距 T 秒','跨资金费','原档首笔 UTC','终点首笔 UTC'],rows,
               ['time']+['text']*8+['price']*2+['text']*5+['price']*2+['bp']*3+['num','text','time','time'])
    book.table(changes,3,['锚点 T  ·  UTC','P 原向','J 新向','3 分钟','6 分钟','3 分钟起价','3 分钟终价','6 分钟起价','6 分钟终价'],
               flip,['time']+['text']*4+['price']*4)


def wave(book):
    sh=book.sheet(4,'提前判断与独立波段覆盖','波段方向一栏按市场划分。同向、反向和漏报合计等于波段数。未匹配和方向相反分开。',
                  [20,11,11,11,11,11,13,13,14,14,14])
    r=pd.read_csv(EARLY/'results/recall.csv')
    s=pd.read_csv(EARLY/'results/summary.csv').query("reference=='any' and side=='all'").set_index(['model','lag'])
    data=[]
    for row in r.query("model in @MAIN and event_shift==0 and lag in (180,360)").itertuples():
        x=s.loc[row.model,row.lag]
        market={'all':'全部','long':'上涨','short':'下跌'}[row.market]
        extras=[x.n,x.early,x.net_bp,x.stress_bp] if row.market=='all' else [None]*4
        data.append([LABELS[row.model],row.lag,market,row.waves,row.aligned,row.opposite,row.miss,*extras])
    book.table(sh,3,['方法','收到秒','波段方向','波段数','同向','反向','漏报','提醒总数','严格提前对','每端 7\n净基点','每端 15\n净基点'],
               data,['key','num','text']+['num']*6+['bp']*2)


def book_test(book):
    sh=book.sheet(5,'后半年盘口  |  2026 年 6 至 11 月','名单不同的行不可直接相减。自主选时组与 30 个月的权重不同，两段没有拼接。',
                  [24,16,12,10,10,13,14,14,11,14])
    s=pd.read_csv(HERE/'results/summary.csv').query("reference=='any'").set_index(['clock','scope','model','lag','side'])
    rows=[]
    for clock,scope,label,models in [('hour','primary','整半点完整',['P','C','N','G']),
                     ('quarter','primary','平移完整',['P','C','N','G']),
                     ('offset','primary','N 所选时点',['P','C','N','Y']),
                     ('offset','own_P_all','量价单独选时',['P']),('offset','own_H','异常回退选时',['H']),
                     ('offset','own_C','宽档单独选时',['C'])]:
        for k in models:
            for lag in (180,360):
                a,l,h=[s.loc[clock,scope,k,lag,z] for z in ('all','long','short')]
                rows.append([label,k,lag,a.n,a.right,a.rate,f'{int(l.right)}/{int(l.n)}',f'{int(h.right)}/{int(h.n)}',a.early,a.net_bp])
    book.table(sh,3,['清单','方法','收到秒','条数','对','准确率','多  对/总','空  对/总','提前对','净基点'],rows,
               ['key','text','num','num','num','percent','text','text','num','bp'])


def notes(book):
    sh=book.sheet(6,'如何复查  |  UTC 时间','仅含公开历史资料和静态计算值。全部相对路径从 direction-regimes/near 目录开始。',
                  [20,25,25,25,25],freeze=0)
    sh.merge_range(3,0,3,4,'指标与出处',book.strip)
    for i,(key,note) in enumerate([
        ('目标','月均至少 20 条。两档总体及多空分别至少 70%。另查相对对照的改进区间。'),
        ('逐月','“P 同时达标”检查该月至少 20 条且主档总体至少 70%，仅供描述。'),
        ('训练','五次按时间向前训练，四个月训练窗，间隔至少一天，六个月测试。'),
        ('原档和慢档','按 T 后 180 秒、360 秒开始各找 10 秒内首笔，分别观察其后 30 分钟。'),
        ('价格','每 BTC 以 USDT 计价。表内成交时刻显示到整秒，原始 CSV 保留毫秒。'),
        ('P、J、Q','P 使用量价，J 在相同锚点加入第二分钟，Q 要求方向一致且当时未触线。'),
        ('C、N、Y、G、H','C 为宽档，N 再加近档，Y 错配昨日近档，G 沿用原判断，H 为异常回退。'),
        ('严格提前','收到前未碰线。收到后首次触及上下 20 基点在第 5 至不足 30 分钟，且首次方向和终点均对。'),
        ('独立波段','每 5 分钟独立扫描并去重 60 分钟，首次触及前 5 至 30 分钟收到即可匹配。'),
        ('送达状态','原档预留 60 秒，按已结束分钟判断。碰过 20 基点为已动，收盘距离达到 15 且未触线为靠近。'),
        ('时间限制','收件时间是假设，实际可成交价格未知。固定持有期只用来统一对照。'),
        ('数据异常','2024-07-11 有 1 分钟成交量不一致，全天逐笔替代后入选和方向不变。'),
        ('仓库','sin199/btc-v18  /  research/near-book-51e5798'),
        ('方向研究','price/README.md    ·    price/results/ledger.csv.gz    ·    price/market/quotes.csv.gz'),
        ('时效研究','arrival/README.md    ·    arrival/results/ledger.csv.gz'),
        ('盘口研究','BOOK.md    ·    results/summary.csv    ·    delay/summary.csv')],4):
        sh.write(i,0,key,book.cell('key',i%2))
        sh.merge_range(i,1,i,4,note,book.cell('left',i%2))
        sh.set_row(i,25)


def build(path):
    book=Book(path)
    for write in [overview,monthly,calls,wave,book_test,notes]:
        write(book)
    book.w.close()


if __name__=='__main__':
    build(Path(sys.argv[1]))
