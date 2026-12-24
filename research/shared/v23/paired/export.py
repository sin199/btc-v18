"""User-facing Chinese workbook and CSV. Reads the already scored, checked files only."""
import argparse
import csv
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from xlsxwriter import Workbook

HERE=Path(__file__).resolve().parent
TZ=timezone(timedelta(hours=8))
REPO='https://github.com/sin199/btc-v18/'
H=(30,45,60)
DIRECTION={'1':'涨','-1':'跌','0':'平','':''}
STATE=dict(verified='已核验',missing='缺测',pending='待核验',missed='漏发',upcoming='未到窗口')
SHEETS=['核验概览','逐条方向','更新时间','签发存证','连续判断','试采D1','读表说明']
FIELDS=['位置','分钟','状态','签发时间','D1','D2','实际','D1 结果','D2 结果','换向影响','起点价','到期价',
        '应到时间','首笔成交时间','较到期晚 ms','首笔编号','前一笔时间','前一笔编号','前一笔价',
        '起点成交时间','起点编号','报价已过 ms','起点替换价','替换后实际','非重叠抽查','所属收盘',
        '过去 60 分钟','D1 上涨分','D2 上涨分','签发原件 SHA-256']


def read(path):
    with path.open(newline='',encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def bj(value):
    if value in ('',None):
        return ''
    seconds,fraction=divmod(int(value),1000)
    return datetime.fromtimestamp(seconds,TZ).strftime('%Y-%m-%d %H:%M:%S')+f'.{fraction:03}'


def number(x):
    if x in ('',None):
        return ''
    return float(x) if '.' in str(x) or 'e' in str(x).lower() else int(x)


def grade(hit):
    return {'1':'正确','0':'错误','':''}[hit]


def compact(r,alt):
    status=r['state']
    effect=''
    if status=='verified':
        if r['d1']==r['d2']:
            effect='同向'
        elif r['hit_d2']=='1':
            effect='改对'
        elif r['hit_d1']=='1':
            effect='改错'
        else:
            effect='平价均错'
    v=lambda name:r.get(name,'')
    return [number(r['slot']),number(r['horizon']),STATE[status],bj(v('issued')),
            DIRECTION[v('d1')],DIRECTION[v('d2')],DIRECTION[v('actual')],grade(v('hit_d1')),
            grade(v('hit_d2')),effect,number(v('price')),number(v('end_price')),bj(v('due')),
            bj(v('end_t')),number(v('end_delay_ms')),number(v('end_id')),bj(v('previous_t')),
            number(v('previous_id')),number(v('previous_price')),bj(v('start_t')),number(v('start_id')),
            number(v('quote_age_ms')),number(alt.get('first_price')),DIRECTION[alt.get('alternative','')],
            '入选' if v('spaced')=='1' else '',bj(v('bar')),DIRECTION[v('trend')],
            number(v('prob_d1')),number(v('prob_d2')),v('sha256')]


class Book:
    def __init__(self,path):
        self.wb=Workbook(path,{'strings_to_urls':False,'strings_to_formulas':False})
        self.wb.set_properties(dict(title='V23 未来方向核验',author='BTC Research',
                                    created=datetime(2026,12,25,tzinfo=timezone.utc)))
        self.pages={name:self.wb.add_worksheet(name) for name in SHEETS}
        for name,sheet in self.pages.items():
            sheet.hide_gridlines(2)
            sheet.set_default_row(22)
            sheet.set_zoom(90 if name==SHEETS[0] else 85)
            sheet.set_tab_color('#0B7767' if name==SHEETS[0] else '#789AA1')
            sheet.set_landscape()
            sheet.fit_to_pages(1,0)
            sheet.set_margins(.35,.35,.55,.55)
            sheet.set_footer('&LV23   ·   OKX   ·   BTC-USDT-SWAP&R&P / &N')
        self.title=self.style(bg_color='#123643',font_color='white',bold=True,font_size=17,indent=1)
        self.lead=self.style(bg_color='#E1F1ED',font_color='#085A4E',bold=True,indent=1)
        self.subtitle=self.style(bg_color='#F0F5F5',font_color='#425B65',indent=1)
        self.th=self.style(bold=True,bg_color='#285265',font_color='white',align='center')
        self.link=self.style(font_color='#05675B',underline=True,indent=1)
        self.ok=self.style(bg_color='#DDF2E9',font_color='#08674D',bold=True,align='center')
        self.no=self.style(bg_color='#FBE6DF',font_color='#A33A29',align='center')
        self.body={}
        for odd in (0,1):
            for key,fmt in [('text',None),('money','#,##0.0###'),('count','0'),('pct','0.00%'),
                            ('lift','+0.00%;[Red]-0.00%;0.00%'),('p','0.000000')]:
                spec={'align':'center','bg_color':'#F2F7F7' if odd else '#FFFFFF'}
                if fmt:spec['num_format']=fmt
                self.body[odd,key]=self.style(**spec)

    def style(self,**opts):
        return self.wb.add_format(dict({'font_name':'Microsoft YaHei','font_size':10,
            'font_color':'#143947','valign':'vcenter'},**opts))

    def subtable(self,name,title,subtitle,columns,widths,rows,formats=None,freeze=4):
        sheet=self.pages[name]
        if len(columns)!=len(widths):
            raise ValueError('wrong widths '+name)
        for i,w in enumerate(widths):
            sheet.set_column(i,i,w)
        # Keep the title within the common first columns so it stays visible while scrolling.
        span=min(len(widths)-1,7)
        sheet.merge_range(0,0,0,span,title,self.title)
        sheet.set_row(0,36)
        sheet.merge_range(1,0,1,span,subtitle,self.subtitle)
        sheet.set_row(1,27)
        sheet.write_row(2,0,columns,self.th)
        sheet.set_row(2,27)
        sheet.freeze_panes(3,freeze)
        sheet.repeat_rows(0,2)
        for i,values in enumerate(rows,3):
            if len(values)!=len(columns):raise ValueError(name)
            for j,x in enumerate(values):
                style=self.body[(i-3)%2,(formats or {}).get(j,'text')]
                if x in ('改对','正确'):style=self.ok
                if x in ('改错','错误'):style=self.no
                sheet.write(i,j,x,style)
        if rows:sheet.autofilter(2,0,2+len(rows),len(columns)-1)
        return sheet

    def intro(self,summary,timing,total,finished):
        sheet=self.pages[SHEETS[0]]
        for i,w in enumerate([13,11,11,12,14,12,14,15,13,13,11,11]):
            sheet.set_column(i,i,w)
        sheet.merge_range('A1:L1','V23    /    BTC 永续方向核验      D1 与 D2',self.title)
        sheet.set_row(0,42)
        sheet.merge_range('A2:L2','OKX   ·   BTC-USDT-SWAP     |     北京时间 2026-12-24 10:10 至 12-25 08:05     |     '+
                          ('窗口结束' if finished else '中途快照，尚未结束'),self.subtitle)
        sheet.set_row(1,28)
        sheet.freeze_panes(5,1)
        sheet.merge_range('A4:L4','01    同一批已核验方向      每个期限单独计分',self.lead)
        sheet.write_row(4,0,['期限','已签发','已核验','D1 对','D1 准确率','D2 对','D2 准确率',
                             'D2 − D1','固定涨','固定跌','待核','缺测'],self.th)
        def rng(col):
            return f"'逐条方向'!${col}$4:${col}${3+total}"
        def ratio(v,n):
            return v/n if n else ''
        for i,h in enumerate(H):
            s=summary[str(h)]
            n=s['verified']
            ref=i+6
            def count(col,val):
                return f'=COUNTIFS({rng("B")},$A{ref},{rng(col)},"{val}")'
            records=[(h,None,'count'),(s['issued'],f'=C{ref}+K{ref}+L{ref}','count'),
                     (n,count('C','已核验'),'count'),(s['d1']['correct'],count('H','正确'),'count'),
                     (s['d1']['accuracy'],f'=IFERROR(D{ref}/C{ref},"")','pct'),
                     (s['d2']['correct'],count('I','正确'),'count'),
                     (s['d2']['accuracy'],f'=IFERROR(F{ref}/C{ref},"")','pct'),
                     (s['lift'],f'=IF(C{ref}=0,"",G{ref}-E{ref})','lift'),
                     (ratio(s['up'],n),count('G','涨').replace('=','=IFERROR(',1)+f'/C{ref},"")','pct'),
                     (ratio(s['down'],n),count('G','跌').replace('=','=IFERROR(',1)+f'/C{ref},"")','pct'),
                     (s['pending'],count('C','待核验'),'count'),(s['missing'],count('C','缺测'),'count')]
            for j,(value,formula,fmt) in enumerate(records):
                style=self.body[i%2,fmt]
                if formula:
                    sheet.write_formula(i+5,j,formula,style,'' if value is None else value)
                else:
                    sheet.write(i+5,j,value,style)
            sheet.set_row(i+5,30)
        sheet.merge_range('A10:L10','02    分歧与非重叠抽查      先按签发时钟抽取，再核对方向',self.lead)
        sheet.write_row(10,0,['期限','同向','分歧','D2 改对','D2 改错','平价','漏发','抽查已核验',
                              '抽查 D1 对','抽查 D2 对','实际涨','实际跌'],self.th)
        for i,h in enumerate(H):
            s=summary[str(h)]
            p=s['spaced']
            sheet.write_row(11+i,0,[h,s['same'],s['changed'],s['rescued'],s['broken'],s['flat'],
                s['missed'],p['verified'],p['d1']['correct'],p['d2']['correct'],s['up'],s['down']],
                self.body[i%2,'count'])
        sheet.merge_range('A16:L16','03    多空分开看      预测某方向时的正确率，及实际出现该方向时的识别率',self.lead)
        sheet.write_row(16,0,['期限','模型','判涨','判涨正确','判涨正确率','判跌','判跌正确率','判跌正确',
                              '涨识别率','跌识别率','已核验','平价'],self.th)
        for i,h in enumerate(H):
            s=summary[str(h)]
            for j,k in enumerate(('d1','d2')):
                m=s[k]
                vals=[h,k.upper(),m['up_verified'],m['up_correct'],m['up_precision'],m['down_verified'],
                      m['down_precision'],m['down_correct'],m['up_recall'],m['down_recall'],s['verified'],s['flat']]
                for c,v in enumerate(vals):
                    sheet.write(17+i*2+j,c,v,self.body[i%2,'pct' if c in (4,6,8,9) else 'text'])
        for j,t in enumerate([
                '价格持平记错。缺测和漏发单列，不按 K 线补发。固定涨、固定跌也使用同一批已核验时点。',
                '签发时刻取程序实际生成新判断的毫秒。三个期限不能相加，五分钟相邻判断会共享未来行情。',
                '主比较为 60 分钟。即使本批达到预设条件，不足一天的观测也无法证明长期胜率。',
                '试采 D1 使用更早的五组独立原件，未混入本页。个人打开网页后首次可见的样本也另存。']):
            sheet.merge_range(24+j,0,24+j,11,t,self.subtitle)
        sheet.merge_range('A30:L30','04    成交时钟与数据可追溯性',self.lead)
        if timing:
            x=timing['quote_age_ms']
            a=timing['receipt_ms']
            end=timing['end_delay_ms']
            msg=f"报价距签发的中位间隔 {x.get('median','—')} ms，最大 {x.get('max','—')} ms。收盘至签发最长 {a.get('max','—')} ms。到期首笔最晚偏移 {end.get('max','—')} ms。"
            sheet.merge_range('A31:L31',msg,self.subtitle)
        sheet.merge_range('A32:L32','原件和计分代码的链接见“读表说明”。本文件展示研究样本，无法证明用户实际看到的时间。',self.subtitle)
        sheet.print_area('A1:L32')
        sheet.fit_to_pages(1,1)

    def explain(self):
        s=self.pages[SHEETS[-1]]
        s.set_column(0,0,24)
        s.set_column(1,1,105)
        s.merge_range(0,0,0,1,'V23    /    读表说明',self.title)
        s.set_row(0,36)
        rules=[
          ('相同起点','每个五分钟收盘一组。使用真实签发时 OKX 最近一笔有效成交，报价到签发不超过 5000 ms。'),
          ('方向','两个模型各自独立判断未来 30、45、60 分钟到期时的涨跌。上涨分是模型输出，不能当作已验证的概率。'),
          ('首笔成交','按签发毫秒加期限查到期首笔。前一笔须早于时限，首笔须在时限至其后 15 秒内，编号必须连续。'),
          ('起点替换','保持到期时刻，改用签发时或稍后首笔成交，仅作敏感性核对。主结果始终使用原签发起点价。'),
          ('实际变化','实际指到期价相对原签发价格的涨跌。平价时两版都记错。方向没有签发或缺失证据时不算已核验。'),
          ('非重叠','从首组开始，下一条签发须晚于或等于此前保留组的到期时间加 15 秒。先抽后核。'),
          ('连续判断','连续预定时点同一模型同一方向组成一段。换向或漏发后重新计段。每组均有独立原件和报价时钟。'),
          ('时间证明','点开签发存证的提交号。Git 时间由客户端指定，另保存远端读回时间及 API 响应日期，均非独立可信时间戳。'),
          ('分母','百分比只比较已核验项。差值为准确率之差，例如 2.00% 对应 2 个百分点。本页全部时间均为北京时间。'),
          ('工作簿','概览顶部从逐条方向计数。其余统计为核验快照。筛选记录不改变研究分母。')]
        for i,(a,b) in enumerate(rules,1):
            s.write(i,0,a,self.lead)
            s.write(i,1,b,self.subtitle)
            s.set_row(i,30)
        for i,(name,url) in enumerate([
          ('预先登记',REPO+'blob/118cb2bc0c52b078aaa4192eb142be2ab1176355/research/shared/v23/paired/PLAN.md'),
          ('计分与复算',REPO+'tree/research/shared/research/shared/v23/paired'),
          ('原件与逐笔',REPO+'tree/research/v23-d2-ledger-118cb2b/research/shared/v23/paired/window')],12):
            s.write(i,0,name,self.lead)
            s.write_url(i,1,url,self.link,'打开 GitHub 研究文件')


def export(folder,out,partial=False):
    read_json=lambda name:json.loads((folder/name).read_text())
    summary=read_json('results/summary.json')
    raw=read(folder/'results/paired.csv')
    extras=read_json('diagnostics/diagnostics.json')
    alt={(r['bar'],r['horizon']):r for r in read(folder/'diagnostics/alternative.csv')}
    combined=[compact(r,alt.get((r['bar'],r['horizon']),{})) for r in raw]
    if not partial and (len(raw)!=792 or any(r[2] in ('待核验','未到窗口') for r in combined)):
        raise ValueError('study incomplete')
    out.mkdir(parents=True,exist_ok=False)
    with (out/'V23-directions.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(combined)
    book=Book(out/'V23-D2.xlsx')
    book.intro(summary,extras['timing'],len(raw),not partial)
    book.subtable(SHEETS[1],'V23    /    按签发时间逐条核对',
                  '北京时间（含毫秒） · OKX    |    K、L 列是主起点与终点    |    W、X 列仅核对起点延迟',
                  FIELDS,[10,10,13,30,9,9,9,12,12,13,14,14,30,30,17,17,30,17,14,30,17,16,16,16,16,30,17,16,16,70],
                  combined,{10:'money',11:'money',18:'money',22:'money',27:'p',28:'p'},4)
    times=read(folder/'freshness/input_times.csv')
    tcols=['bar','exchange_clock','swap_received','index_received','mark_received',
           'start_t','quote_received','issued']
    detail=[[bj(r[k]) for k in tcols]+[int(r['start_id']),float(r['start_price']),int(r['quote_age_ms'])]+
            [DIRECTION[r[k+'_'+str(h)]] for k in ('d1','d2') for h in H] for r in times]
    book.subtable(SHEETS[2],'V23    /    每期行情的更新时间',
                  '每次收盘的永续、指数、标记与起点成交分别保留时间。同方向可能来自不同输入。',
                  ['所属收盘','交易所时钟','永续收到','指数收到','标记收到','起点成交','报价收到','实际签发',
                   '起点编号','起点价','报价已过 ms','D1 · 30','D1 · 45','D1 · 60','D2 · 30','D2 · 45','D2 · 60'],
                  [30]*8+[16,14,17]+[12]*6,detail,{9:'money'},1)
    commits=read(folder/'publication.csv')
    records=[]
    for a in commits:
        records.append([int(a['batch']),bj(a['bar']),bj(a.get('issued')),bj(a.get('committed')),
                        bj(a.get('confirmed')),bj(a.get('http_date')),number(a.get('lead_ms')),
                        a['commit'][:9],a.get('sha256','')])
    target=book.subtable(SHEETS[3],'V23    /    GitHub 首次提交与远端回读',
                        '提前量取首次 30 分钟到期减远端回读时间。HTTP 日期仅精确到秒。点击提交号查看原件。',
                        ['批次','所属收盘','签发时间','Git 提交','远端回读','HTTP 日期','提前量 ms','提交号','原件 SHA-256'],
                        [10,30,30,30,30,30,17,19,70],records,freeze=2)
    for i,r in enumerate(commits,3):
        target.write_url(i,7,REPO+'commit/'+r['commit'],book.link,r['commit'][:9])
    runs=read(folder/'diagnostics/runs.csv')
    book.subtable(SHEETS[4],'V23    /    同方向连续签发的记录',
                  '期限独立。相邻时点同向才合并，漏发或改判都开始新段。首条缺测时正确与核验均为 0。',
                  ['分钟','模型','方向','首条时间','末条时间','签发数','已核验','正确','首条已核','首条正确'],
                  [11,11,11,30,30,12,12,12,13,13],
                  [[int(r['horizon']),r['model'].upper(),DIRECTION[r['sign']],bj(r['first_issued']),bj(r['last_issued'])]+
                   [int(r[k]) for k in ('count','verified','correct','first_verified','first_correct')] for r in runs],
                   freeze=3)
    pilot=read(folder/'pilot.csv')
    book.subtable(SHEETS[5],'D1    /    主窗口之前的五组试采',
                  '这些原件只有 D1 方向，没有参与两版比较。每组按实际发出时间独立核验。',
                  ['签发时间','起点价','分钟','方向','应到时间','前一笔编号','前一笔时间','首笔编号','首笔时间','终点价','结果'],
                  [30,14,10,10,30,17,30,17,30,14,11],
                  [[bj(r['issued']),float(r['price']),int(r['minutes']),DIRECTION[r['side']],bj(r['due']),
                    int(r['previous_id']),bj(r['previous_t']),int(r['end_id']),bj(r['end_t']),
                    float(r['end_price']),grade(r['hit'])] for r in pilot],{1:'money',9:'money'},2)
    book.explain()
    book.wb.close()


def verify(folder,out):
    from openpyxl import load_workbook
    with (out/'V23-directions.csv').open(encoding='utf-8-sig',newline='') as f:
        header,*rows=csv.reader(f)
    if header!=FIELDS or len(rows)!=3*264:
        raise ValueError('invalid CSV')
    wb=load_workbook(out/'V23-D2.xlsx',data_only=True)
    if wb.sheetnames!=SHEETS:
        raise ValueError('missing sheet')
    s=wb[SHEETS[0]]
    for i,h in enumerate(H,6):
        part=[r for r in rows if int(r[1])==h]
        v=[r for r in part if r[2]=='已核验']
        n=len(v)
        hit=lambda col,val:sum(r[col]==val for r in v)
        d1,d2=hit(7,'正确'),hit(8,'正确')
        proportion=lambda x:x/n if n else None
        want=[h,sum(bool(r[3]) for r in part),n,d1,proportion(d1),d2,proportion(d2),proportion(d2-d1),
              proportion(hit(6,'涨')),proportion(hit(6,'跌')),sum(r[2]=='待核验' for r in part),
              sum(r[2]=='缺测' for r in part)]
        for j,val in enumerate(want,1):
            actual=s.cell(i,j).value
            if actual!=val and not (isinstance(actual,float) and isinstance(val,float) and abs(actual-val)<1e-12):
                raise ValueError((h,i,j,actual,val))
    if wb[SHEETS[1]].max_row!=795 or wb[SHEETS[1]].max_column!=len(FIELDS):
        raise ValueError('wrong detail sheet')
    for sheet in wb:
        for cells in sheet.iter_rows():
            if any(c.data_type=='e' for c in cells):
                raise ValueError('Excel error')
    wb.close()
    formulas=load_workbook(out/'V23-D2.xlsx',data_only=False,read_only=True)
    if sum(c.data_type=='f' for row in formulas[SHEETS[0]] for c in row)!=33:
        raise ValueError('formula coverage')
    formulas.close()
    print('Workbook verified: 7 sheets, 33 formulas, 792 scheduled horizon rows')


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('output',type=Path)
    ap.add_argument('--partial',action='store_true')
    args=ap.parse_args()
    export(args.folder,args.output,args.partial)
    verify(args.folder,args.output)
