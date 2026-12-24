"""One UTF-8 trade table and a checked workbook. Time and IDs are kept as text."""
import csv
from datetime import datetime
import math
from openpyxl import load_workbook
from xlsxwriter import Workbook
from xlsxwriter.utility import xl_col_to_name

from build import HORIZONS, LABELS, TZ, bj, flat, require, select

HEAD = ['样本','位置','分钟','状态','预定收盘','实际签发','起点价','D1','D2','D3','实际',
        'D1 对','D2 对','D3 对','前一小时','首次到期前存证','非重叠','起点成交时间','起点编号',
        '应到时间','前一笔时间','前一笔价格','前一笔编号','到期首笔时间','首笔价格','首笔编号',
        '到期延迟 ms','报价距签发 ms','远端回读时间','第一版提交','原件 SHA-256','主批原签发','主批原起点',
        'D1 与前条','D2 与前条','D3 与前条']
META = [12,8,8,12,27,27,13,7,7,7,8,8,8,8,11,18,11,27,16,27,27,13,16,27,13,16,14,16,27,46,68,27,13]
META += [14]*3
SUMMARY = ['样本','分钟','已核验','D1 对','D1 准确率','D2 对','D2 准确率','D3 对','D3 准确率',
           '固定涨对','固定跌对','漏发','到期未核','待核验']
SIZES = [14,9,11,10,14,10,14,10,14,12,12,10,12,10]
BIAS = ['样本','分钟','版本','已签发','判涨','判跌','判跌比例','实际涨','涨判对','涨识别率','实际跌','跌判对','跌识别率']
D = {-1:'跌',1:'涨',0:'平',None:''}
CALLS = ('改判涨','改判跌','再次判涨','再次判跌','无前条')


def call(row,i):
    if 'sides' not in row or i>=len(row['sides']):
        return ''
    if 'prior_sides' not in row:
        return '无前条'
    side = row['sides'][i]
    return ('再次判' if side==row['prior_sides'][i] else '改判')+D[side]


def row_data(s,r):
    sides = r.get('sides',[])
    y = r.get('actual')
    signed = 'issued' in r
    hit = [int(x==y) if y is not None else '' for x in sides]
    return [s['label'],r['slot'],r['horizon'],LABELS[r['state']],bj(r['bar']),bj(r.get('issued')),
            r.get('price'),*([D[x] for x in sides]+['']*(3-len(sides))),D[y],*(hit+['']*(3-len(hit))),
            D[r.get('trend')],('是' if r['early'] else '否') if signed else '',
            ('是' if r['spaced'] else '否') if signed else '',bj(r.get('start_t')),r.get('start_id'),
            bj(r.get('due')),bj(r.get('previous_t')),r.get('previous_price'),r.get('previous_id'),
            bj(r.get('end_t')),r.get('end_price'),r.get('end_id'),
            r['end_t']-r['due'] if y is not None else None,r['issued']-r['start_t'] if signed else None,
            bj(r.get('confirmed')),r.get('commit'),r.get('sha'),bj(r.get('parent_issued')),r.get('parent_price'),
            *(call(r,i) for i in range(3))]


def rate(n,d):
    return n/d if d else ''


def write(data,folder):
    cells = []
    for s in data:
        for entry in zip(*(flat(s,j) for j in range(3))):
            cells.extend(row_data(s,r) for r in entry)
    require(len(cells)==sum(s['count'] for s in data)*3 and all(len(row)==len(HEAD) for row in cells),
            'detail dimensions')
    csvpath = folder/'V23.csv'
    with csvpath.open('x',newline='',encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(HEAD)
        w.writerows(cells)
    path = folder/'V23.xlsx'
    require(not path.exists(),'workbook already exists')
    wb = Workbook(path,{'strings_to_formulas':False,'strings_to_urls':False})
    wb.set_properties(dict(title='V23 · BTC 方向准确率',author='BTC Research',
                          created=datetime(2026,12,25,tzinfo=TZ)))
    def fmt(**values):
        return wb.add_format(dict(font_name='Microsoft YaHei',font_size=10,valign='vcenter',
                                  font_color='#173942')|values)
    title = fmt(bold=True,font_color='white',font_size=15,bg_color='#113B43',indent=1)
    note = fmt(font_color='#456369',bg_color='#ECF5F2',text_wrap=True,indent=1)
    header = fmt(font_color='white',bg_color='#206662',bold=True,align='center')
    group = fmt(bold=True,bg_color='#D6EEE9',font_color='#085D54',indent=1)
    styles = {}
    for i,bg in enumerate(('#FFFFFF','#F2F7F6')):
        for kind,params in {
                'base':{},'pct':{'num_format':'0.00%','bold':True,'font_color':'#00675E'},
                'win':{'bold':True,'font_color':'#05695B','bg_color':'#DAF3EB'},
                'loss':{'font_color':'#994B30','bg_color':'#FBEDE7'},
                'text':{'num_format':'@'},'left':{'align':'left','indent':1,'text_wrap':True}
                }.items():
            styles[i,kind] = fmt(**(dict(align='center',bg_color=bg)|params))
    def sheet(name,heading,desc,widths,freeze):
        sh = wb.add_worksheet(name)
        sh.hide_gridlines(2)
        sh.set_landscape()
        sh.fit_to_pages(1,0)
        sh.set_zoom(90)
        sh.set_default_row(23)
        sh.set_tab_color('#0D776C')
        sh.set_row(0,34)
        sh.set_row(1,35)
        sh.merge_range(0,0,0,min(13,len(widths)-1),heading,title)
        sh.merge_range(1,0,1,min(13,len(widths)-1),desc,note)
        for i,width in enumerate(widths):
            sh.set_column(i,i,width)
        sh.freeze_panes(*freeze)
        return sh
    partial = not all(s['complete'] for s in data)
    overview = sheet('准确率','V23   /   OKX 永续 · 未来方向'+(' · 阶段数据' if partial else ''),
                     '每行仅比较同批、同期限。主批的 D3 为空。判对数除以已核验数，平价算错。不同期限和批次不可相加。',SIZES,(4,2))
    sides = sheet('多空识别','多空判断与实际方向',
                  '按各批全部已签发记录统计判涨和判跌。识别率只使用已核验、实际为该方向的样本，平价不进入两侧。',[14,10,9,11,10,10,14,11,10,14,11,10,14],(3,3))
    turns = sheet('延续与转向','提前判对的转向与误判',
                  '转向指真实到期涨跌与签发前一小时收盘涨跌相反。平衡准确率是实际上涨和实际下跌两侧识别率的平均。缺一侧时留空。',
                  [14,9,9,13,13,14,13,13,13,13,13,13,13,14],(3,3))
    calls = sheet('改判与重复','方向改变后，下一段行情判断得准吗',
                  '每个版本与前五分钟同期限原件比较。首条或漏发后的第一条无前条。只按本条到期成交核验。各组仅作描述，不能当作独立样本。',
                  [15,10,10,15,11,11,11,14,12,12,12,12],(3,3))
    detail = sheet('逐条原件','逐条方向、价格和存证',
                   '北京时间，成交编号按文本保留。正确为 1，错误为 0，未核验留空。各期限读取同一原件。修正副批另列原签发时间和主批原价。',META,(3,4))
    detail.write_row(2,0,HEAD,header)
    detail.autofilter(2,0,len(cells)+2,len(HEAD)-1)
    for i,values in enumerate(cells):
        stripe = (i//3)%2
        for col,value in enumerate(values):
            kind = 'base'
            if col in (11,12,13) and value in (1,0):
                kind = 'win' if value else 'loss'
            elif col in (18,22,25,29,30):
                kind = 'text'
            elif col==3 and value in ('漏发','到期未核'):
                kind = 'loss'
            detail.write(3+i,col,value,styles[stripe,kind])
    last = len(cells)+3
    def amount(col):
        return f"'逐条原件'!${col}$4:${col}${last}"
    expected = {}
    at = 2
    for rule,name in (('all','全部签发 · 原预案'),('early','首次到期前已存证 · 三项时间均提前'),
                      ('spaced','非重叠抽查 · 先按签发间隔抽取，再核价')):
        overview.merge_range(at,0,at,len(SUMMARY)-1,name,group)
        at += 1
        overview.write_row(at,0,SUMMARY,header)
        at += 1
        for i,s in enumerate(data):
            for j,h in enumerate(HORIZONS):
                rows = select(flat(s,j),rule)
                known = [r for r in rows if r['state']=='verified']
                n,num = len(known),at+1
                count = lambda f:sum(int(f(r)) for r in rows)
                args = f"{amount('A')},$A{num},{amount('C')},$B{num}"
                if rule!='all':
                    args += ','+amount('P' if rule=='early' else 'Q')+',"是"'
                def formula(col,expr,value,pct=False):
                    style = styles[i%2,'pct' if pct else 'base']
                    overview.write_formula(at,col,'='+expr,style,value)
                    expected[num,col+1] = value
                def tally(col,letter,value,n):
                    formula(col,f'COUNTIFS({args},{amount(letter)},"{value}")',n)
                overview.write_row(at,0,[s['label'],h],styles[i%2,'base'])
                tally(2,'D','已核验',n)
                for m in range(3):
                    col = 3+2*m
                    if m>=len(s['models']):
                        overview.write_row(at,col,['',''],styles[i%2,'base'])
                        continue
                    right = sum(r['sides'][m]==r['actual'] for r in known)
                    formula(col,f'SUMIFS({amount("LMN"[m])},{args})',right)
                    formula(col+1,f'IF($C{num}=0,"",{xl_col_to_name(col)}{num}/$C{num})',
                            rate(right,n),True)
                for col,y in ((9,1),(10,-1)):
                    tally(col,'K',D[y],sum(r['actual']==y for r in known))
                for col,key in ((11,'missed'),(12,'missing'),(13,'pending')):
                    if col==11 and rule!='all':
                        overview.write(at,col,'',styles[i%2,'base'])
                    else:
                        tally(col,'D',LABELS[key],count(lambda r:r['state']==key))
                at += 1
        at += 1
    sides.write_row(2,0,BIAS,header)
    pos = 3
    for i,s in enumerate(data):
        for j,h in enumerate(HORIZONS):
            rows = [r for r in flat(s,j) if 'issued' in r]
            for m,model in enumerate(s['models']):
                down = sum(r['sides'][m]==-1 for r in rows)
                values = [s['label'],h,model.upper(),len(rows),len(rows)-down,down,rate(down,len(rows))]
                for side in (1,-1):
                    actual = [r for r in rows if r.get('actual')==side]
                    right = sum(r['sides'][m]==side for r in actual)
                    values.extend([len(actual),right,rate(right,len(actual))])
                for c,value in enumerate(values):
                    sides.write(pos,c,value,styles[i%2,'pct' if c in (6,9,12) else 'base'])
                pos += 1
    sides.autofilter(2,0,pos-1,len(BIAS)-1)
    turns.write_row(2,0,['样本','分钟','版本','涨后跌','判对涨后跌','跌后涨','判对跌后涨','转向识别率',
                          '延续总数','误判为反转','判对上涨','判对下跌','平衡准确率','过去或到期平'],header)
    pos = 3
    for i,s in enumerate(data):
        for j,h in enumerate(HORIZONS):
            rows = [r for r in flat(s,j) if r['state']=='verified']
            rising = [r for r in rows if r['actual']==1]
            falling = [r for r in rows if r['actual']==-1]
            up_down = [r for r in falling if r['trend']==1]
            down_up = [r for r in rising if r['trend']==-1]
            continuing = [r for r in rows if r['actual']*r['trend']>0]
            turned = len(up_down)+len(down_up)
            for m,model in enumerate(s['models']):
                def correct(group):
                    return sum(r['sides'][m]==r['actual'] for r in group)
                x,y = correct(rising),correct(falling)
                balanced = (x/len(rising)+y/len(falling))/2 if rising and falling else ''
                values = [s['label'],h,model.upper(),len(up_down),correct(up_down),
                          len(down_up),correct(down_up),rate(correct(up_down)+correct(down_up),turned),
                          len(continuing),len(continuing)-correct(continuing),x,y,balanced,
                          len(rows)-turned-len(continuing)]
                for column,value in enumerate(values):
                    turns.write(pos,column,value,styles[i%2,'pct' if column in (7,12) else 'base'])
                pos += 1
    turns.autofilter(2,0,pos-1,13)
    calls.write_row(2,0,['样本','分钟','版本','与前条比较','已签发','已核验','正确数','准确率',
                          '实际涨','实际跌','平价','待核或缺测'],header)
    pos = 3
    for s in data:
        for j,h in enumerate(HORIZONS):
            signed = [r for r in flat(s,j) if 'issued' in r]
            for m,model in enumerate(s['models']):
                groups = {tag:[r for r in signed if call(r,m)==tag] for tag in CALLS}
                require(sum(map(len,groups.values()))==len(signed),'change partition')
                for tag,members in groups.items():
                    verified = [r for r in members if r['state']=='verified']
                    n = len(verified)
                    hits = sum(r['sides'][m]==r['actual'] for r in verified)
                    counts = [sum(r['actual']==a for r in verified) for a in (1,-1,0)]
                    values = [s['label'],h,model.upper(),tag,len(members),n,hits,rate(hits,n),*counts,len(members)-n]
                    for col,value in enumerate(values):
                        calls.write(pos,col,value,styles[(pos//5)%2,'pct' if col==7 else 'base'])
                    pos += 1
    calls.autofilter(2,0,pos-1,11)
    notes = sheet('口径与证据','研究范围与原件入口',
                  '只记录真实签发与同所到期价格。浏览器实际看见的时刻可能不同。本表不含交易或盈利判断。',[22,96],(2,0))
    lines = [(s['label'],bj(s['start'])[:16]+' 至 '+bj(s['rows'][-1]['bar'])[:16]+'。'+s['note']) for s in data]
    lines += [('固定方向','同批全部判涨和全部判跌的正确次数。观察后才能知道这段行情哪一边更多。'),
              ('签发与核价','签发时起点成交至多 5 秒前。到期后首笔成交须在 15 秒内，前一笔严格早于到期且成交编号连续。'),
              ('存证','首次到期前已存证要求第一版提交、远端回读和对应 HTTP 日期都早于签发后 30 分钟。研究端保存的时间记录不等于独立证明。'),
              ('非重叠','每期限从首条签发起选取，下一条签发不得早于上一保留条的到期时刻加 15 秒。入选后再核价。'),
              ('证据限制','不到两天的高度重叠观察无法证明稳定胜率。D3 在看过部分主批结果后才提出，两个批次不能累加。')]
    for i,(name,desc) in enumerate(lines):
        notes.set_row(i+2,43)
        notes.write(i+2,0,name,styles[i%2,'base'])
        notes.write(i+2,1,desc,styles[i%2,'left'])
    for i,s in enumerate(data):
        notes.write(len(lines)+2+i,0,s['label'],styles[i%2,'base'])
        notes.write_url(len(lines)+2+i,1,s['repo']+'tree/'+s['branch']+'/'+s['folder']+'window',
                        string='打开 GitHub 签发与到期证据')
    wb.close()
    with csvpath.open(encoding='utf-8-sig') as f:
        checked = list(csv.reader(f))
    require(checked[0]==HEAD and len(checked)==len(cells)+1,'CSV roundtrip')
    for original,exported in zip(cells,checked[1:]):
        require(['' if x is None else str(x) for x in original]==exported,'CSV values')
    book = load_workbook(path,data_only=True,read_only=True)
    require(book.sheetnames==['准确率','多空识别','延续与转向','改判与重复','逐条原件','口径与证据'],'sheet order')
    grid = list(book['准确率'].values)
    for (r,c),value in expected.items():
        found = grid[r-1][c-1]
        require((value=='' and found is None) or (value!='' and math.isclose(found,value,abs_tol=1e-12)),
                'incorrect formula result')
    require(book['逐条原件'].max_row==last,'workbook coverage')
    for actual,expected_row in zip(book['逐条原件'].iter_rows(min_row=4,values_only=True),cells):
        require(all((ref in ('',None) and value is None) or value==ref
                    for value,ref in zip(actual,expected_row)), 'workbook detail')
    book.close()
    print('Verified workbook formulas',len(expected),'and all trade rows',len(cells))
