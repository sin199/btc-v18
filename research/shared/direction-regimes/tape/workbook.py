"""Chinese post-run audit sheets for the two distinct delayed-receipt populations."""
from datetime import datetime
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import xlsxwriter
from openpyxl import load_workbook

ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/'tape'
NAVY,TEAL,BLUE,INK='#102A3C','#006F68','#385B78','#182E3D'
KEY={'D':'原保留方向 D','G':'原模型 G','C':'价格模型 C','F':'价格与主动量 F',
     'follow':'跟随前 90 秒','fade':'逆前 90 秒','up':'始终多','down':'始终空'}
SIDE={'all':'全部','short':'空','long':'多'}


def load(name):
    return pd.read_csv(HERE/'results'/name)


def side(k):
    return '多' if k>0 else ('空' if k<0 else '未判')


def stamp(t):
    z=pd.Timestamp(t,unit='ms',tz='UTC')
    return [z.strftime('%Y-%m-%d %H:%M'),z.tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M')]


def price(cents):
    return cents/100 if cents>0 else None


def change(a,b):
    if a==b:
        return '都对' if a else '都错'
    return '改对' if b else '改错'


def build_rows():
    q=load('quotes.csv.gz').set_index(['t','lag'])
    old=pd.read_csv(ROOT/'observed/outcomes.csv.gz').query('lag==2').set_index('t')
    screen=load('screen.csv')
    pred=pd.read_csv(HERE/'locked/calls.csv')
    inp=pd.read_csv(HERE/'locked/inputs.csv').set_index('t')
    sym=pd.read_csv(HERE/'symmetry/locked/directions.csv').set_index('t')
    book=load('ledger.csv.gz').set_index(['t','key','lag'])
    rows=[]
    for r in screen.itertuples():
        t=r.t
        now=q.loc[(t,150)]
        row=book.loc[(t,'D',150)]
        before=old.loc[t]
        assert r.both_later_120==row.right
        rows.append([*stamp(t),side(r.s),change(r.original_120,r.both_later_120),
            r.original_120,r.later_start_120,r.both_later_120,r.both_later_300,
            int(row.early),price(before.entry),price(before.end),price(now.entry),price(now.end),
            int(now.wait_ms),int(now.exit_wait_ms),row.net_bp])
    yield ('迟半分钟','同一批 737 条提醒，晚 30 秒后谁变了',
           '相对判断时间 T。原始比较 T+120 秒与 T+1920 秒。只晚入场保留原终点。两端都晚改用 T+150 秒和 T+1950 秒。1 为判对，0 为判错。',
           ['判断 UTC','判断 北京时间','方向','原始对比两端都晚','原始','只晚入场','两端都晚','延迟 330 秒','提前且对','原始起价','原始终价','晚后起价','晚后终价','起价等毫秒','终价等毫秒','净基点'],
           ['t']*4+['i']*5+['v']*4+['i','i','f'],[24,24,10,22,11,13,14,15,14,16,16,16,16,16,16,14],rows)
    rows=[]
    for r in pred.itertuples():
        t=r.t
        u=inp.loc[t]
        now=q.loc[(t,150)]
        g,c,f=[book.loc[(t,k,150)] for k in 'GCF']
        stress=book.loc[(t,'F',330)]
        flow=[]
        for m in ['60','30']:
            a,b=u['buy'+m],u['sell'+m]
            flow.append((a-b)/(a+b) if a+b>0 else None)
        f0=sym.at[t,'F0']
        right0=int(now.valid and (now.end-now.entry)*f0>0)
        rows.append([*stamp(t),side(r.G),side(r.C),side(r.F),change(c.right,f.right),
                g.right,c.right,f.right,stress.right,f.early,price(now.entry),price(now.end),
                *flow,f.net_bp,'是' if r.screen else '否',change(g.right,f.right),
                side(f0),right0,change(g.right,right0)])
    yield ('方向对照','同一批 665 个检验时点，主动量能改对多少',
           '2024 年 12 月至 2026 年 11 月。原 G、价格 C、价格与主动量 F 均看延迟 150 秒后 30 分钟。净基点与提前条件按 F。另表保留标识样本重叠。F0 去掉固定偏向，仅事后诊断。',
           ['判断 UTC','判断 北京时间','原 G','价格 C','加量 F','C 与 F 比较','G 对','C 对','F 对','F 330 秒对','F 提前且对','参考起价','参考终价','前 60 秒净量比','后 30 秒净量比','净基点','另表保留',
            'G 与 F 比较','事后 F0','F0 对','G 与 F0 比较'],
           ['t']*6+['i']*5+['v','v','p','p','f','t','t','t','i','t'],[24,24,11,12,11,15,10,10,10,15,16,16,16,19,19,15,13,16,14,11,16],rows)
    monthly=load('monthly.csv')
    rows=[]
    for m,d in monthly.groupby('month'):
        live=d[d['sample']=='screen36'].set_index('lag')
        test=d[(d['sample']=='test24')&(d.lag==150)].set_index('key')
        period=pd.to_datetime(screen.t,unit='ms',utc=True).dt.strftime('%Y-%m')
        a=screen[period==m]
        part=[m,len(a),a.original_120.sum(),a.both_later_120.sum(),
              ((a.original_120==0)&(a.both_later_120==1)).sum(),
              ((a.original_120==1)&(a.both_later_120==0)).sum(),
              live.loc[150,'rate'],live.loc[330,'rate']]
        if len(test):
            part+=[test.loc['F','n'],*[test.loc[k,'right'] for k in 'GCF'],
                  test.loc['F','rate'],test.loc['F','early'],test.loc['F','net_bp']]
        else:
            part+=[None]*7
        rows.append(part)
    yield ('逐月','36 个月的时点与判对数量',
           '左栏按已保留的 737 条对照分钟价与晚 30 秒的两个端点。右栏单列 665 个模型检验时点，前 12 个月属训练与隔离阶段，留空。UTC 归月。',
           ['月份','保留数','原判对','晚后对','改对','改错','晚后正确率','330 秒正确率','检验数','G 对','C 对','F 对','F 正确率','F 提前且对','F 净基点'],
           ['t']+['i']*5+['p','p']+['i']*4+['p','i','f'],[14,11,11,11,11,11,17,17,11,11,11,11,16,16,15],rows)
    rows=[]
    for r in load('summary.csv').itertuples():
        rows.append(['保留 36 月' if r.sample=='screen36' else '检验 24 月',KEY[r.key],SIDE[r.side],r.lag,r.n,r.right,r.rate,
                     r.early,r.both_late,r.early_both_late,r.priced,r.gross_bp,r.funding_bp,r.net_bp,r.stress_bp])
    yield ('多空与成本','同一时点比较各模型、延迟和成本',
           '两延迟均对和均提前且对固定用 150 秒与 330 秒，跨行不要相加。价格用同一来源的首笔聚合成交。每端 7 基点，压力成本每端 15 基点。',
           ['样本','方法','方向','延迟秒','数量','判对','准确率','提前且对','两延迟均对','均提前且对','可核费用','毛基点','资金费基点','净基点','压力净基点'],
           ['t']*3+['i']*3+['p']+['i']*4+['f']*4,[17,22,11,12,11,11,14,14,17,17,15,15,17,15,16],rows)
    rows=[]
    for r in load('recall.csv').itertuples():
        rows.append(['保留 36 月' if r.sample=='screen36' else '检验 24 月',KEY[r.key],SIDE[r.market],r.lag,
                     r.shift,r.n,r.aligned,r.opposite,r.miss,r.aligned/r.n])
    yield ('波段覆盖','预警方向与全市场独立波段',
           '波段触及时刻来自分钟线。偏移为 0 秒时按分钟起点，偏移 59 秒时按分钟末段。提前 5 至 30 分钟才计覆盖，同一波段只计一次。',
           ['样本','方法','波段方向','送达秒','首触偏移秒','波段数','预警同向','预警相反','无提醒','同向覆盖率'],
           ['t']*3+['i']*6+['p'],[18,23,15,13,17,15,15,15,15,17],rows)


def publish(path):
    b=xlsxwriter.Workbook(path,{'strings_to_urls':False,'strings_to_formulas':False})
    b.set_properties({'author':'BTC Research','title':'BTCUSDT 永续 · 接收时间与主动量复核',
                      'created':datetime(2026,12,26)})
    def fmt(**kv):
        return b.add_format(dict(font_name='Microsoft YaHei',font_size=11,valign='vcenter',**kv))
    banner=fmt(bold=True,bg_color=NAVY,font_color='white',indent=1)
    header=fmt(bold=True,bg_color=TEAL,font_color='white',text_wrap=True,align='center')
    sub=fmt(bg_color='#E7F2F3',font_color=BLUE,indent=1,text_wrap=True)
    text=fmt(font_color=BLUE,indent=1,text_wrap=True)
    good=fmt(bg_color='#DFF4EB',font_color=TEAL,bold=True)
    bad=fmt(bg_color='#FCEAE5',font_color='#A23B20',bold=True)
    num={'t':'General','p':'0.00%','i':'#,##0','v':'#,##0.00','f':'0.00;[Red]-0.00;0.00'}
    form={(i,k):fmt(bg_color=['#FFFFFF','#F0F5F7'][i],font_color=INK,num_format=v,align='center')
          for i in (0,1) for k,v in num.items()}
    summary=load('summary.csv').set_index(['sample','key','side','lag'])
    flags=load('screen.csv')
    change_count=load('transitions.csv')
    x=change_count.query('side=="all" and lag==120 and before=="original" and after=="both_later"').iloc[0]
    first=b.add_worksheet('阅读指引')
    first.set_paper(9)
    first.fit_to_pages(1,1)
    first.hide_gridlines(2)
    first.set_column(0,0,23)
    first.set_column(1,5,14)
    def line(i,s,formatting,h):
        first.merge_range(i,0,i,5,s,formatting)
        first.set_row(i,h)
    line(0,'BTCUSDT 永续   /   晚半分钟查看时，方向还有用吗',banner,39)
    line(1,'历史模拟。开盘价与公开聚合成交只作参照，无法确定实际收到和成交时的价格。',sub,38)
    line(3,'01   已保留的 737 条   ·   2023 年 12 月至 2026 年 11 月',banner,29)
    for i,label in enumerate(['场景','数量','判对','正确率','看多对','看空对']):
        first.write(4,i,label,header)
    first.set_row(4,27)
    def stat(i,label,n,right,long,short):
        for j,(v,k) in enumerate(zip([label,n,right,right/n,long,short],['t','i','i','p','i','i'])):
            first.write(i,j,v,form[i%2,k])
        first.set_row(i,24)
    def table(i,cohort,key,d,label):
        a=summary.loc[(cohort,key,'all',d)]
        stat(i,label,int(a.n),int(a.right),int(summary.loc[(cohort,key,'long',d),'right']),
             int(summary.loc[(cohort,key,'short',d),'right']))
    for i,col,label in [(5,'original_120','原分钟开盘价'),(6,'later_start_120','只晚入场')]:
        stat(i,label,len(flags),int(flags[col].sum()),int(flags.loc[flags.s==1,col].sum()),
             int(flags.loc[flags.s==-1,col].sum()))
    table(7,'screen36','D',150,'两端都晚 30 秒')
    table(8,'screen36','D',330,'两端再晚 3 分钟')
    line(9,f'起止都推迟 30 秒后，{x.gained} 条由错转对，{x.lost} 条由对转错。可在“迟半分钟”按改对、改错筛选。',text,43)
    line(11,'02   后 24 个月的 665 个检验时点   ·   延迟 150 秒',banner,29)
    for i,label in enumerate(['模型','数量','判对','正确率','看多对','看空对']):
        first.write(12,i,label,header)
    first.set_row(12,27)
    for i,k in enumerate('GCF',13):
        table(i,'test24',k,150,KEY[k])
    line(16,'G 负责选时。C 读取 G 和前 90 秒的价格，F 再加主动买卖量。F 比 G 少判对 30 条，132 次改判中有 131 次从空转多。',text,46)
    line(17,'事后去掉固定偏向，F0 判对 364 条，仍低于 G 的 368 条。可在“方向对照”最右侧核对改判。两组有 479 个时点重叠。',sub,46)
    line(18,'方向由参考价起算，通常观察 30 分钟。平价或缺价计错。净基点已含每端 7 基点及资金费。',text,43)
    line(19,'提前且对要求收到前未先走出 20 基点，收到后至少 5 分钟才首次同向触及 20 基点，且半小时后仍同向。波段覆盖单独统计。',sub,45)
    line(20,'sin199/btc-v18   ·   RG04   ·   无真实通知或下单，历史数据已多次研究。',banner,33)
    for title,name,info,cols,types,sizes,items in build_rows():
        sh=b.add_worksheet(title)
        assert len(cols)==len(types)==len(sizes)
        sh.hide_gridlines(2)
        sh.set_tab_color(TEAL if title in ('迟半分钟','方向对照') else BLUE)
        sh.set_zoom(90)
        sh.merge_range(0,0,0,len(cols)-1,name,banner)
        sh.merge_range(1,0,1,len(cols)-1,info,sub)
        sh.set_row(0,34)
        sh.set_row(1,37)
        sh.set_row(2,31)
        sh.freeze_panes(3,2 if title in ('迟半分钟','方向对照') else 1)
        for j,name in enumerate(cols):
            sh.set_column(j,j,sizes[j])
            sh.write(2,j,name,header)
        for i,record in enumerate(items,3):
            sh.set_row(i,21)
            assert len(record)==len(cols)
            for j,v in enumerate(record):
                value=None if pd.isna(v) else (v.item() if isinstance(v,np.generic) else v)
                sh.write(i,j,value,form[(i+1)%2,types[j]])
        sh.autofilter(2,0,len(items)+2,len(cols)-1)
        if title in ('迟半分钟','方向对照'):
            col=3 if title=='迟半分钟' else 5
            for word,style in [('改对',good),('改错',bad)]:
                sh.conditional_format(3,col,len(items)+2,col,
                                      {'type':'text','criteria':'containing','value':word,'format':style})
        sh.set_landscape()
        sh.set_paper(9)
        sh.fit_to_pages(1,1 if title=='逐月' else 0)
        sh.repeat_rows(0,2)
    b.close()


def validate(path):
    b=load_workbook(path,read_only=True,data_only=True)
    read=lambda name:list(b[name].values)[3:]
    a=read('迟半分钟')
    c=read('方向对照')
    m=read('逐月')
    assert (len(a),len(c),len(m))==(737,665,36)
    assert len(set(r[0] for r in a))==737 and len(set(r[0] for r in c))==665
    assert sum(r[4] for r in a)==425
    def correct(side,x,y):
        return int(x is not None and y is not None and
                   (side=='多' and x<y or side=='空' and x>y))
    for r in a:
        assert correct(r[2],r[9],r[10])==r[4] and correct(r[2],r[11],r[10])==r[5]
        assert correct(r[2],r[11],r[12])==r[6]
        assert r[3]==change(r[4],r[6])
    for r in c:
        for j in [2,3,4]:
            assert correct(r[j],r[11],r[12])==r[j+4]
        assert r[5]==change(r[7],r[8]) and r[17]==change(r[6],r[8])
        assert r[19]==correct(r[18],r[11],r[12]) and r[20]==change(r[6],r[19])
    assert sum(v[16]=='是' for v in c)==479
    assert sum(v[2]!=v[4] for v in c)==132 and sum(v[2]=='空' and v[4]=='多' for v in c)==131
    assert [sum(r[j] for r in c) for j in (6,7,8,19)]==[368,344,338,364]
    for r in m:
        assert sum(z[6] for z in a if z[0].startswith(r[0]))==r[3]
        assert sum(z[8] for z in c if z[0].startswith(r[0]))==(r[11] or 0)
    assert len(read('多空与成本'))==54 and len(read('波段覆盖'))==108
    print('validated 737+665 rows across two overlapping lists, 36 UTC months, 54 summaries, 108 coverage rows')
    b.close()


if __name__=='__main__':
    assert __debug__
    destination=Path(sys.argv[1])
    publish(destination)
    validate(destination)
