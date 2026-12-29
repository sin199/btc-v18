"""Produce offline, Chinese-language review files only from an audited snapshot."""
import argparse
import csv
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path

from verify_d4 import verify, check, H, N, MODELS, CONTROLS

HERE=Path(__file__).resolve().parent
ZONE=timezone(timedelta(hours=8))
LABELS=dict(d1='D1',d2='D2',d3='D3',d4='D4',up='始终涨',down='始终跌',trend='沿上小时',fade='逆上小时')
SIDE={1:'涨',-1:'跌',0:'平'}
STATE={'missed':'漏发','pending':'待核验','missing':'到期缺测','verified':'已核验'}
COLUMNS=[
    ('slot','位置'),('bar','计划时间（北京）'),('horizon','分钟'),('state','状态'),
    ('issued','实际研究签发（北京）'),('price','起点价'),('d4','D4方向'),('strong','强信号'),
    ('due','到期时间（北京）'),('end_price','到期首价'),('actual','实际'),('hit_d4','D4正确'),
    ('d1','D1方向'),('hit_d1','D1正确'),('d2','D2方向'),('hit_d2','D2正确'),
    ('d3','D3方向'),('hit_d3','D3正确'),('trend','上一小时'),('hit_trend','顺势正确'),
    ('hit_fade','逆势正确'),('before_30','提前存证'),('spaced','非重叠'),
    ('start_id','起点成交编号'),('start_t','起点成交（北京）'),('quote_age_ms','价龄毫秒'),
    ('previous_id','到期前一编号'),('previous_t','到期前一笔（北京）'),('previous_price','前一价格'),
    ('end_id','到期成交编号'),('end_t','到期首笔（北京）'),('end_delay_ms','到期延时毫秒'),
    ('checked','核验完成（北京）'),('batch','存证批次'),('commit','首个原件提交'),
    ('confirmed','远端回读（北京）'),('http_date','HTTP 日期（北京）'),('sha256','原件 SHA-256'),
    ('feed_last','行情到齐（北京）'),('taker_at','主动成交收到（北京）'),('score','延续分'),
    ('post_first','签发后首价'),('post_hit','改起点后正确')]
TIMES={'bar','issued','due','start_t','previous_t','end_t','checked','confirmed','http_date','feed_last','taker_at'}
SIDES=set(MODELS)|{'actual','trend'}
FLAGS={'strong','before_30','spaced'}
PRICES={'price','previous_price','end_price','post_first'}
NUMERICS={'slot','horizon','quote_age_ms','end_delay_ms','batch','post_hit'}
IDS={'start_id','previous_id','end_id'}


def fmt(t):
    return datetime.fromtimestamp(int(t)/1000,ZONE).isoformat(sep=' ',timespec='milliseconds')[:-6]


def val(row,k):
    v=row.get(k)
    if v in ('',None) or (row['state']=='missed' and k=='spaced'):
        return None
    if k in TIMES:
        return fmt(v)
    if k in SIDES:
        return SIDE[int(v)]
    if k=='state':
        return STATE[v]
    if k in FLAGS:
        return '是' if v=='True' else '否'
    if k in PRICES or k=='score':
        return float(v)
    if k in NUMERICS or k.startswith('hit_'):
        return int(v)
    return str(v)


def details(folder):
    with (folder/'post-issue.csv').open() as f:
        post={(r['bar'],r['horizon']):r for r in csv.DictReader(f)}
    with (folder/'comparison.csv').open() as f:
        for row in csv.DictReader(f):
            if row['state']=='upcoming':
                continue
            extra=post.get((row['bar'],row['horizon']))
            if extra:
                row.update(post_first=extra['first'],post_hit=extra['post_issue'])
            yield [val(row,k) for k,_ in COLUMNS]


def pct(a):
    return '—' if a is None else f'{a*100:.2f}%'


def hits(data):
    return f"{data['correct']}/{data['n']}" if data['n'] else '—'


MAX_MISSED=N*5//100


def coverage_note(missed,finished=False):
    # No extension or replacements. The numerator can grow only at remaining slots.
    remaining=MAX_MISSED-missed
    if finished:
        return f'完整窗口的签发覆盖率为 {pct((N-missed)/N)}，'+(
            '低于 95%，未满足复验条件。' if remaining<0 else '达到 95% 的签发覆盖率要求。')
    if remaining<0:
        return (f'累计漏发已超出上限 {-remaining} 组。即使余下位置全部签发，'
                f'完整窗口的覆盖率最高也只有 {pct((N-missed)/N)}，无法达到 95%。')
    if not remaining:
        return '已经达到漏发上限。余下位置必须全部签发，才能达到 95% 的覆盖率。'
    return f'要达到 95% 的签发覆盖率，余下位置最多还可漏发 {remaining} 组。'


def paired_early(rows,h,key,strict):
    """Compare two signed directions at identical, early, settled timestamps."""
    g=[r for r in rows if r['horizon']==str(h) and r['state']=='verified' and r['before_30']=='True']
    check(len(g)==strict['verified']==strict[key]['n']==strict['d4']['n'],'paired denominator')
    changed=[r for r in g if r['d4']!=r[key]]
    rescued=sum(int(r['actual'])*int(r['d4'])>0 for r in changed)
    broken=sum(int(r['actual'])*int(r[key])>0 for r in changed)
    net=rescued-broken
    check(net==strict['d4']['correct']-strict[key]['correct'],'paired net')
    high=sum(r['strong']=='True' for r in changed)
    check(sum(r['strong']=='True' for r in g)==strict['strong']['n'],'paired strong')
    return [f'{h} 分钟',LABELS[key],len(g),len(changed),rescued,broken,len(changed)-rescued-broken,
            net if g else '—',f"{high}/{strict['strong']['n']}" if strict['strong']['n'] else '—']


def pair_table(rows,results):
    return [paired_early(rows,h,k,results[str(h)]['strict']) for k in ('fade','d1','d2','d3') for h in H]


def strong_comparison(q):
    """Keep the strong subset fixed to the signed D4 flags for every comparator."""
    d=q['strong']
    controls=q['strong_controls']
    check(all(controls[k]['n']==d['n'] for k in CONTROLS),'strong control denominator')
    if not d['n']:
        return dict(best=[],gain=None)
    top=max(controls[k]['correct'] for k in CONTROLS)
    return dict(best=[k for k in CONTROLS if controls[k]['correct']==top],
                gain=d['correct']-top)


def compact(payload,audit,rows):
    wanted=('slot','bar','horizon','state','issued','price','d4','strong','due','end_price','actual',
            'hit_d4','d1','d2','d3','trend','before_30','spaced','start_id','start_t','quote_age_ms',
            'previous_id','previous_t','previous_price','end_id','end_t','end_delay_ms','checked',
            'commit','confirmed','post_first','post_hit','feed_last','hit_fade')
    index={k:i for i,(k,_) in enumerate(COLUMNS)}
    fields=('issued','verified','missed','pending','missing','upcoming','early','published','called_up',
            'called_down','up_recall','down_recall','up_precision','down_precision','flat','strong',
            'strong_issued','strong_share','strong_verified_share','strong_controls','regime',
            'changes','disagreement','gain','gain_rate','best','worthy_of_replication',
            'strong_reaches_target','criteria','interval')+('d4',)+CONTROLS
    stats={}
    for h,q in payload['results'].items():
        r={k:q[k] for k in fields if k in q}
        r['strong_comparison']=strong_comparison(q)
        for k in ('strict','spaced'):
            r[k]={z:q[k][z] for z in ('d4','best','gain','gain_rate','verified','strong')}
        r['days']=[dict(day=i+1,**{z:v[z] for z in ('d4','verified','gain','gain_rate','best')})
                   for i,v in enumerate(q['days']) if v['issued'] or v['missed']]
        r['post']=audit['extra']['post_issue'][h]
        stats[h]=r
    return dict(asof=fmt(payload['asof']),finished=payload['finished'],batches=audit['batches'],
                stats=stats,cols=wanted,labels=LABELS,tip=audit['head'],
                rows=[[row[index[k]] for k in wanted] for row in rows])


def website(path,data):
    raw=(HERE/'review.html').read_text(encoding='utf-8')
    check(raw.count('__STUDY_PAYLOAD__')==1,'template')
    view=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    with path.open('x',encoding='utf-8') as f:
        f.write(raw.replace('__STUDY_PAYLOAD__',view))


def workbook(path,data,rows):
    import xlsxwriter as xw
    wb=xw.Workbook(path)
    wb.set_properties(dict(title='V23 D4 · OKX BTC 永续方向核验',author='V23 research'))
    summary=wb.add_worksheet('方向核验')
    sides=wb.add_worksheet('多空与分歧')
    day=wb.add_worksheet('逐日')
    grid=wb.add_worksheet('逐条')
    methods=wb.add_worksheet('核验说明')
    def style(**styles):
        return wb.add_format(dict(font_name='Microsoft YaHei',font_size=10,align='center',
                                  valign='vcenter',font_color='#183841',**styles))
    def heading(bg,size,left=True):
        return wb.add_format(dict(font_name='Microsoft YaHei',font_size=size,align='left' if left else 'center',
                                  valign='vcenter',indent=1 if left else 0,bold=True,font_color='white',bg_color=bg))
    title=heading('#10383F',15)
    hd=heading('#1F625E',10,False)
    band=heading('#275760',10)
    note=wb.add_format(dict(font_name='Microsoft YaHei',font_size=10,align='left',indent=1,
                            valign='vcenter',font_color='#37535A',bg_color='#F0F5F3',text_wrap=True))
    formats={}
    fmts={'normal':'General','pct':'0.00%','price':'#,##0.0','decimal':'0.000000',
          'delta':'+0.00%;[Red]-0.00%;0.00%','count':'0','id':'@'}
    for j in range(2):
        for tag,num in fmts.items():
            formats[j,tag]=style(bg_color=('#FFFFFF','#F1F6F6')[j],num_format=num)
    def cell(sheet,i,j,v,k='normal',formula=None):
        f=formats[i%2,k]
        if formula is not None:
            sheet.write_formula(i,j,formula,f,v if v is not None else '')
        elif v is None:
            sheet.write_blank(i,j,None,f)
        elif isinstance(v,str):
            sheet.write_string(i,j,v,f)
        else:
            sheet.write_number(i,j,v,f)
    def top(sheet,label,n,freeze=3):
        sheet.hide_gridlines(2)
        sheet.set_default_row(23)
        sheet.set_row(0,36)
        sheet.merge_range(0,0,0,n-1,label,title)
        sheet.set_row(1,30)
        status='窗口结束' if data['finished'] else '阶段数据，尚未结束'
        if data['coverage_blocked']:
            status+='    ·    签发覆盖率不足，无法通过本轮验收'
        sheet.merge_range(1,0,1,n-1,'北京时间  '+data['asof']+'    ·    OKX  BTC-USDT-SWAP    ·    '+status,note)
        sheet.set_column(0,n-1,14)
        sheet.freeze_panes(freeze,1)
        sheet.set_landscape()
        sheet.fit_to_pages(1,0)
        sheet.set_tab_color('#09776D')
        sheet.set_zoom(90)
    def header(sheet,line,labels):
        sheet.set_row(line,27)
        sheet.write_row(line,0,labels,hd)

    top(grid,'逐条原件与同所相邻成交    /    1 为对，0 为错，空白未计分',len(COLUMNS))
    header(grid,2,[v for _,v in COLUMNS])
    grid.freeze_panes(3,4)
    for j,(key,_) in enumerate(COLUMNS):
        width=29 if key in TIMES else 21 if key in IDS else 48 if key=='commit' else 71 if key=='sha256' else 16
        grid.set_column(j,j,width)
    for i,row in enumerate(rows,3):
        for j,(k,_) in enumerate(COLUMNS):
            num='price' if k in PRICES else 'decimal' if k=='score' else 'id' if k in IDS else 'normal'
            cell(grid,i,j,row[j],num)
    last=len(rows)+3
    grid.autofilter(2,0,last-1,len(COLUMNS)-1)
    grid.conditional_format(3,11,last-1,11,dict(type='cell',criteria='==',value=1,
        format=wb.add_format(dict(font_color='#006555',bg_color='#D6EFE6'))))
    grid.conditional_format(3,11,last-1,11,dict(type='cell',criteria='==',value=0,
        format=wb.add_format(dict(font_color='#914722',bg_color='#F9EAE2'))))
    def rg(col):
        return "'逐条'!$"+col+"$4:$"+col+"$"+str(last)
    def counts(h,*filt):
        args=[rg('C'),str(h)]
        for col,val in filt:
            args.extend([rg(col),str(val) if isinstance(val,int) else '"'+val+'"'])
        return '=COUNTIFS('+','.join(args)+')'
    def line(sheet,i,values,percent=(),delta=(),formula=None):
        for j,v in enumerate(values):
            cell(sheet,i,j,v,'pct' if j in percent else 'delta' if j in delta else 'normal',
                 (formula or {}).get(j))

    top(summary,'V23 D4   /   BTC 永续方向核验',10)
    header(summary,2,['期限（分）','正确','已核验','准确率','已签发','待核验','到期缺测','漏发','非重叠对/总','提前存证对/总'])
    summary.set_column(8,9,19)
    header(summary,8,['期限（分）','D4','D1','D2','D3','固定涨','固定跌','沿上小时','逆上小时','领先最强对照'])
    header(summary,14,['期限（分）','强信号正确','强信号核验','强信号准确率','强信号签发','占已签发','占已核验','签发后重核','重核分母','改变对错'])
    summary.merge_range(23,0,23,9,'仅看 D4 强信号    /    各对照均取相同时点，表内为正确数',band)
    header(summary,24,['期限（分）','D4 对/总']+[LABELS[k] for k in CONTROLS]+['净增正确'])
    header(summary,29,['期限（分）','提前存证对/总','非重叠对/总'])
    summary.set_column(1,3,17)
    summary.merge_range(29,3,29,9,'同批最强对照（并列全部显示）',hd)
    top(sides,'D4 的多空偏向与分歧',10)
    header(sides,2,['期限（分）','判涨','判跌','实际涨','涨时判对','涨识别率','实际跌','跌时判对','跌识别率','平价'])
    header(sides,8,['期限（分）','判涨命中率','判跌命中率','D2/D3分歧','D4分歧判对','D2分歧判对','D3分歧判对',
                    '延续时对/总','反转时对/总','上小时平价'])
    header(sides,14,['期限（分）','改对D1','改错D1','净增D1','改对D2','改错D2','净增D2','改对D3','改错D3','净增D3'])
    for i,h in enumerate(H):
        d=data['stats'][str(h)]
        r=4+i
        line(summary,i+3,[h,d['d4']['correct'],d['verified'],d['d4']['accuracy'],d['issued'],d['pending'],
                      d['missing'],d['missed'],hits(d['spaced']['d4']),hits(d['strict']['d4'])],(3,),
             formula={1:counts(h,('L',1)),2:counts(h,('D','已核验')),3:f'=IFERROR(B{r}/C{r},"")',
                      4:f'=C{r}+F{r}+G{r}',5:counts(h,('D','待核验')),6:counts(h,('D','到期缺测')),
                      7:counts(h,('D','漏发'))})
        line(summary,i+9,[h]+[d[z]['accuracy'] for z in ('d4',)+CONTROLS]+[d['gain_rate']],range(1,9),(9,))
        a=d['strong']
        post=d['post']
        r+=12
        line(summary,i+15,[h,a['correct'],a['n'],a['accuracy'],d['strong_issued'],d['strong_share'],
                d['strong_verified_share'],post['post_issue_correct'],post['n'],post['changed']],(3,5,6),
             formula={1:counts(h,('H','是'),('L',1)),2:counts(h,('H','是'),('D','已核验')),
                      3:f'=IFERROR(B{r}/C{r},"")',4:counts(h,('H','是')),
                      5:f'=IFERROR(E{r}/E{r-12},"")',6:f'=IFERROR(C{r}/C{r-12},"")'})
        compare=d['strong_comparison']
        correct=[d['strong_controls'][k]['correct'] if a['n'] else None for k in CONTROLS]
        line(summary,i+25,[h,hits(a)]+correct+[compare['gain']])
        line(summary,i+30,[h,hits(d['strict']['strong']),hits(d['spaced']['strong'])])
        summary.merge_range(i+30,3,i+30,9,'、'.join(LABELS[k] for k in compare['best']) or '—',
                            formats[i%2,'normal'])
        up,down=d['up_recall'],d['down_recall']
        line(sides,i+3,[h,d['called_up'],d['called_down'],up['n'],up['correct'],up['accuracy'],
                         down['n'],down['correct'],down['accuracy'],d['flat']],(5,8))
        a,b=d['disagreement'],d['regime']
        line(sides,i+9,[h,d['up_precision']['accuracy'],d['down_precision']['accuracy'],a['d4']['n'],
              a['d4']['correct'],a['d2']['correct'],a['d3']['correct'],hits(b['continuation']['d4']),
              hits(b['reversal']['d4']),b['flat_hour']['d4']['n']],(1,2))
        changes=[]
        for k in ('d1','d2','d3'):
            u=d['changes'][k]
            changes.extend([u['rescued'],u['broken'],u['rescued']-u['broken']])
        line(sides,i+15,[h]+changes)
    for sh,notes in [(summary,['准确率只用已核验记录。平价计错，缺测与漏发不充当正确或错误。三个期限有重叠，不合并成独立试验。',
                               '强信号沿用签发前的固定分界。签发后重核指改用签发后第一笔成交时判对的次数，不替代主表。']),
                     (sides,['判涨与判跌包括尚未到期的原件。识别率以实际方向为分母，判涨或判跌命中率以发出该方向并已核验的样本为分母。',
                             '改对、改错按 D4 对同一笔旧版结果的变化计数。延续或反转是事后分类，仅用于解释。'])]:
        for i,txt in enumerate(notes,20):
            sh.merge_range(i,0,i,9,txt,note)
            sh.set_row(i,36)
    summary.merge_range(34,0,34,9,'净增正确为 D4 正确数减去同批最强对照正确数。提前存证和非重叠分别与强信号取交集。非重叠样本先按全部签发时刻选定，再查看强信号。',note)
    summary.set_row(34,36)
    if data['coverage_note']:
        summary.merge_range(36,0,36,9,data['coverage_note'],note)
        summary.set_row(36,36)
    sides.merge_range(23,0,23,9,'提前存证且已核验    /    D4 与同一组起止成交上的对照相比',band)
    header(sides,24,['期限','对照','已核验','判断不同','改对','改错','分歧均错','净增正确','强信号分歧 / 总'])
    sides.set_column(8,8,20)
    for i,row in enumerate(data['pairs'],25):
        line(sides,i,row)
    sides.merge_range(38,0,38,9,'改对只计 D4 对而对照错，改错只计对照对而 D4 错。净增正确等于改对减改错。最后一列只看 D4 强信号。上小时平价时，逆势基准无方向且计错。',note)
    sides.set_row(38,36)
    top(day,'按预先划定的 24 小时段查看表现',8)
    header(day,2,['第几日','期限（分）','正确','已核验','准确率','最强对照','净增正确','准确率差'])
    day.set_column(5,5,36)
    i=3
    for block in range(len(data['stats']['60']['days'])):
        for h in H:
            d=data['stats'][str(h)]['days'][block]
            best='、'.join(LABELS[k] for k in d['best'])
            line(day,i,[block+1,h,d['d4']['correct'],d['verified'],d['d4']['accuracy'],best,
                        d['gain'] if d['verified'] else None,d['gain_rate']],(4,),(7,))
            i+=1
    day.autofilter(2,0,i-1,7)
    top(methods,'读表与复核',8,2)
    notes=[
        ('窗口','北京时间 2026-12-25 20:30 至 2027-01-08 20:25，共 4,032 个预定位置。每天从 20:30 划分。未结束的日期只算已核验部分。'),
        ('起点','同一个研究签发毫秒、同一笔 OKX 永续成交。研究签发不能证明用户当时已在页面看到。逐条时间为北京时间，保留三位毫秒。'),
        ('到期','从签发时间加对应期限取首笔成交。前笔须早于到期，后笔须在到期后 15 秒内，编号相邻。所有价格为 USDT。'),
        ('比较','所有对照均在 D4 的同一批已核验记录上计分。参考小时平价时，顺势和逆势均不得分。'),
        ('强信号','训练之后只用 30 天的输入确定每个期限绝对分的 90% 分位。强信号准确率目标 70%，同时查看覆盖与样本量。分数并非实际概率。'),
        ('提前存证','首次提交、远端回读、同提交 HTTP 日期均在 30 分钟到期前。提交时钟无法独立证明实际签发时间。'),
        ('非重叠','各期限从首条起，保留下一条签发不早于上一次到期加 15 秒的记录。按签发时刻筛选，即使缺测也占位。'),
        ('判定','主项 60 分钟。全量目标至少 60%，涨跌两侧识别率均高于 50%。阶段结果不能判定通过。详见证据包 PLAN.md。'),
        ('复核','完整证据包附带 verify_d4.py，可用 Python 标准库复核。研究无实盘，也没有依据手续费或中途价格计算盈亏。'),
        ('证据提交',data['tip'])]
    for i,(caption,desc) in enumerate(notes,3):
        methods.write(i,0,caption,band)
        methods.merge_range(i,1,i,7,desc,note)
        methods.set_row(i,54)
    summary.activate()
    wb.close()


def export(folder,out):
    verified=verify(folder)
    payload=json.loads((folder/'summary.json').read_text())
    audit=json.loads((folder/'audit.json').read_text())
    check(all(audit[k]==v for k,v in verified.items()),'audit mismatch')
    rows=list(details(folder))
    check(len(rows)>0,'no observations')
    out.mkdir(parents=True,exist_ok=False)
    data=compact(payload,audit,rows)
    with (folder/'comparison.csv').open() as f:
        data['pairs']=pair_table(list(csv.DictReader(f)),payload['results'])
    missed=data['stats']['60']['missed']
    data['coverage_blocked']=missed>MAX_MISSED
    data['coverage_note']=coverage_note(missed,data['finished'])
    with (out/'V23-D4.csv').open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow([name for _,name in COLUMNS])
        w.writerows(rows)
    website(out/'V23-D4.html',data)
    workbook(out/'V23-D4.xlsx',data,rows)
    print(len(rows),'rows',data['asof'],out)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('snapshot',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    export(args.snapshot,args.out)
