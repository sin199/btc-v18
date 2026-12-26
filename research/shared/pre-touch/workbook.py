"""Create a read-only friendly Chinese workbook. No remote links, formulas or macros."""
from datetime import datetime,timezone
from pathlib import Path
import sys
import math

import numpy as np
import pandas as pd
import openpyxl
import xlsxwriter

ROOT=Path(__file__).resolve().parent
PANELS=[('results','M','触线前选方向'),('cross-results','C','只报可能穿线'),('confirm-results','C','确认后重新判断')]
MIN=60000


def utc(ts):
    return datetime.fromtimestamp(ts/1000,timezone.utc).replace(tzinfo=None)


def score(t):
    return '正确' if t else '未判对'


def detail(b,x,quotes,mode):
    is_watch=mode=='C'
    z=x if is_watch else b
    for t,r in z[z[mode]==1].iterrows():
        s=int(r.a if is_watch else r.M_side)
        j=quotes.loc[t]
        context=b.loc[t]
        ref=(context.H if context.a==1 else context.L)/100
        tag='上沿' if context.a==1 else '下沿'
        first='收到前已触线' if j.touched_before else ('未触线' if j.level_minute<0 else
              ('不足5分钟' if j.level_minute<5 else '至少5分钟'))
        if not j.whole:
            first='路径缺测'
        key='C' if is_watch else 'M'
        net=None
        label='缺测'
        if j.ok:
            label=score((j.end-j.entry)*s>0)
            net=s*((j.end/j.entry-1)*10000-j.fund_bp)-7*(1+j.end/j.entry)
        first_good=(j.whole and not j.touched_before and not j.moved_before and j.first_minute>=5
                    and j.first_side==s and label=='正确')
        yield [utc(t),utc(t+2*MIN),tag,ref,'看多' if s==1 else '看空',j.entry/100 or None,
               j.end/100 or None,label,net,first,'是' if first_good else '否',int(r[key+'_ge']),
               '顺向' if s==context.a else '反向']


def datasets():
    summaries=[]
    months=[]
    for base,rule,name in PANELS:
        q=pd.read_csv(ROOT/base/'summary.csv').query("span=='full' and rule==@rule")
        for row in q.itertuples():
            k={0:'合计',1:'看多',-1:'看空'}[row.side]
            early=row.lead if base=='confirm-results' else row.strict_early
            summaries.append([name,k,int(row.delay),row.n,row.right,row.accuracy,row.monthly,early,
                              row.missing,row.gross,row.net,row.stress])
        for r in pd.read_csv(ROOT/base/'monthly.csv').query('rule==@rule').itertuples():
            passed=r.n>=20 and r.right*10>=r.n*7
            months.append([name,r.month,r.n,r.right,r.right/r.n if r.n else None,r.net,
                           '同时达标' if passed else '未同时达标'])
    yield '多空与延迟','01    三年汇总   /   同一方向看送达后 30 分钟',[
        '方案','方向','延迟分钟','条数','正确','方向正确率','月均条数','提前20bp','缺价','毛幅 bp','净幅 bp','压力净幅 bp'],[
        23,10,12,10,10,15,12,13,9,12,12,15],'ttiiipfiifff',summaries
    yield '逐月','02    自然月   /   同时达标指当月至少 20 条且准确率至少 70%',[
        '方案','月份 UTC','条数','判对','方向正确率','净幅 bp','数量与方向'],[23,16,12,12,16,14,19],'ttiipft',months
    b=pd.read_csv(ROOT/'calls.csv.gz').set_index('t')
    x=pd.read_csv(ROOT/'cross-calls.csv.gz').set_index('t')
    quotes=pd.read_csv(ROOT/'observed/outcomes.csv.gz').query('delay==2').set_index('t')
    for i,kind,name in [(3,'M','触线前判断'),(4,'C','穿线观察')]:
        yield name,f'0{i}    {name}   /   T 后两分钟模拟收到  ·  价格为 USDT  ·  时间为 UTC',[
            '发出 T','收到 T+2','边界','边界价格','判断','收到价格','30分钟后','方向结果','净幅 bp','首次触线','提前20bp','历史高分数','相对边界'],[
            21,21,10,15,10,15,15,13,12,18,12,15,13],'ddtftfftfttit',list(detail(b,x,quotes,kind))
    jump=[]
    z=pd.read_csv(ROOT/'confirm-results/ledger.csv.gz').query('C==1 and delay==2').sort_values('u')
    for r in z.itertuples():
        orig=quotes.loc[r.t]
        jump.append([utc(r.t+2*MIN),utc(r.u),utc(r.u+2*MIN),'看多' if r.side==1 else '看空',r.line/100,
                     orig.entry/100,orig.end/100,score(r.old_hit),r.entry/100,r.end/100,
                     score(r.right),r.first_leg_bp,r.gross,r.net,score(r.rest) if r.room else '原窗口结束',
                     '保持正确' if r.old_hit and r.right else ('对转错' if r.old_hit else
                      ('错转对' if r.right else '均未判对'))])
    yield '确认前后','05    同一批确认   /   原价列含事后筛选  ·  判断时只能使用新价  ·  时间为 UTC',[
        '收到观察','确认收盘 U','收到确认','方向','边界','原起价','原终价','事后原价','新起价','新终价','重算结果',
        '已走毛幅 bp','新毛幅 bp','新净幅 bp','截至原终点','变化'],[21,21,21,10,14,14,14,13,14,14,13,15,14,14,15,15],[
        'd','d','d','t','f','f','f','t','f','f','t','f','f','f','t','t'],jump
    q=pd.read_csv(ROOT/'confirm-results/ledger.csv.gz').query('All60==1 and delay==2').sort_values('u')
    yield '宽松对照','06    全部触线确认   /   按确认先后冷却 60 分钟  ·  时间为 UTC',[
        '观察开始','收到确认','判断','边界价格','收到价格','30分钟后','方向结果','已走毛幅 bp','新净幅 bp'],[
        21,21,11,15,15,15,14,16,14],'ddtffftff',[[utc(r.t),utc(r.u+2*MIN),'看多' if r.side==1 else '看空',r.line/100,
            r.entry/100,r.end/100,score(r.right),r.first_leg_bp,r.net] for r in q.itertuples()]


def write(path):
    assert not path.exists()
    book=xlsxwriter.Workbook(str(path),{'strings_to_formulas':False,'strings_to_urls':False})
    book.set_properties({'title':'BTC 永续｜穿线前后的方向复核','author':'BTC Research',
                         'created':datetime(2026,12,26,0,0,0)})
    navy='#142D43'
    green='#00675A'
    def fmt(**props):
        return book.add_format(dict(font_name='Microsoft YaHei',font_size=11,valign='vcenter',**props))
    title=fmt(bold=True,font_color='white',bg_color=navy,indent=1)
    head=fmt(bold=True,font_color='white',bg_color=green,align='center')
    band=[fmt(bg_color=color,font_color=navy,align='left',indent=1,text_wrap=True)
          for color in ['#ECF3F6','#FFFFFF']]
    index=book.add_worksheet('先读结论')
    index.hide_gridlines(2)
    index.set_column(0,0,19)
    index.set_column(1,1,79)
    index.merge_range('A1:B1','BTCUSDT 永续    /    提醒到手后，还有多少方向优势？',title)
    index.set_row(0,42)
    notes=[
        ('历史模拟','币安，2023-12 至 2026-11。固定规则在历史样本上回放。没有实测消息或成交。'),
        ('核心结果','触线前主模型判对 506/987。只预报穿线判对 475/960。确认后按新价格判对 138/279。均未达到 70%。'),
        ('82% 的分母','960 条里事后才知道有 279 条会在规定时间碰线。先选这 279 条再按观察价计分有 229 条正确。收到确认时必须换成那时的价格。'),
        ('方向口径','正向严格涨跌，平价或缺价不计对。主延迟 2 分钟，之后观察 30 分钟。时间均为 UTC，换算北京时间加 8 小时。'),
        ('费用','每端 7 基点，压力情景每端 15 基点，另扣带符号资金费。1 bp = 0.01%。均值只含有可算价格的记录。'),
        ('提前20bp','对称 0.2% 的首次触及至少在收到 5 分钟后、同向且期末仍同向。确认阶段已碰原线，只看新价格的后续运动。'),
        ('历史高分数','过去 180 天同方向候选中，分数不低于当前的条数。每档只保留小于 80 的时点，再冷却 60 分钟。'),
        ('如何复查','按收到观察时间匹配「穿线观察」和「确认前后」。在「确认前后」按变化筛选「对转错」，对照新旧起算价。'),
        ('宽松对照','放开模型筛选，首触发生在规定范围后再确认，按确认时间冷却。各表可能重叠，不能合并计数。')]
    for i,(label,message) in enumerate(notes,1):
        index.set_row(i,51)
        index.write(i,0,label,head)
        index.write(i,1,message,band[i%2])
    colors=['#F0F5F7','#FFFFFF']
    formats={(letter,j):fmt(num_format=code,bg_color=color,font_color=navy,align='center')
             for j,color in enumerate(colors)
             for letter,code in dict(t='General',i='#,##0',f='#,##0.00;[Red](#,##0.00);0.00',p='0.00%',d='yyyy-mm-dd hh:mm').items()}
    data=list(datasets())
    for name,caption,columns,widths,types,rows in data:
        assert len(columns)==len(widths)==len(types)==len(rows[0])
        s=book.add_worksheet(name)
        s.hide_gridlines(2)
        s.set_tab_color(green)
        s.freeze_panes(2,2)
        s.set_zoom(90)
        s.merge_range(0,0,0,len(columns)-1,caption,title)
        s.set_row(0,36)
        s.set_row(1,31)
        s.write_row(1,0,columns,head)
        for col,width in enumerate(widths):
            s.set_column(col,col,width)
        for i,row in enumerate(rows,2):
            s.set_row(i,22)
            for col,(v,letter) in enumerate(zip(row,types)):
                s.write(i,col,v,formats[letter,i%2])
        s.autofilter(1,0,len(rows)+1,len(columns)-1)
    book.close()
    wb=openpyxl.load_workbook(path,read_only=True)
    assert len(wb.sheetnames)==7
    for name,caption,columns,widths,types,rows in data:
        sheet=wb[name]
        assert sheet.max_row==len(rows)+2 and sheet.max_column==len(columns)
        for a,b in zip(rows,sheet.iter_rows(min_row=3,values_only=True),strict=True):
            for x,y in zip(a,b,strict=True):
                if isinstance(x,(str,datetime)) or x is None:
                    assert x==y
                else:
                    assert math.isclose(x,y,abs_tol=1e-8)
        print(name,len(rows))
    wb.close()


if __name__=='__main__':
    assert __debug__
    write(Path(sys.argv[1]))
