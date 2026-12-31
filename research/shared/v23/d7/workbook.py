"""Readable and filterable Chinese evidence workbook. No formula or external links."""
import argparse
import csv
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

import xlsxwriter

import evidence
import reading as r
from evidence_rows import require

INK='#13283B'
NAVY='#0E2233'
TEAL='#007772'
PETROL='#145966'
AMBER='#92570B'
CORAL='#A93435'
MUTED='#425B6E'
PALE='#E9F6F4'
SKY='#E6F0F9'
RULE='#DFE8EE'
PAPER='#F3F7FA'
FMT={'n':'#,##0;[Red]-#,##0;0','bp':'+0.00;-0.00;0.00','pct':'0.00%',
     'px':'#,##0.0#','time':'yyyy-mm-dd hh:mm:ss.000','ms':'0','id':'0','secs':'0.000'}
C='c'
L='l'
N='n'
B='bp'
T='time'
P='pct'
X='px'


class Book:
    def __init__(self, target, verified):
        self.out=target
        self.data=verified
        self.doc=verified['report']
        self.meta=self.doc['summary']
        self.metrics=verified['brief']['metrics']
        self.slots=r.signals(verified)
        self.book=xlsxwriter.Workbook(target,{'strings_to_formulas':False, 'strings_to_urls':False,
                                              'strings_to_numbers':False})
        self.book.set_properties(dict(title='V23 • OKX BTC 永续前瞻核验', author='V23 研究',
                                      comments='仅研究机前瞻。无实盘，无用户本机账本。',
                                      created=datetime.fromtimestamp(self.meta["asOf"]/1000,timezone.utc).replace(tzinfo=None)))
        self.formats={}
        self.title=self.fmt(bg_color=NAVY,font_color='white',font_size=16,bold=True,indent=1)
        self.subtitle=self.fmt(bg_color=SKY,font_color=INK,indent=1,text_wrap=True)
        self.band=self.fmt(bg_color=PETROL,font_color='white',bold=True,indent=1)
        self.col=self.fmt(bg_color=INK,font_color='white',bold=True,align='center',text_wrap=True)
        self.note=self.fmt(bg_color=PAPER,font_color=MUTED,indent=1,text_wrap=True)
        self.badge=self.fmt(bg_color=PALE,font_color=TEAL,font_size=13,bold=True,indent=1)
        self.alert=self.fmt(bg_color='#FFF2DB',font_color=AMBER,bold=True,indent=1,text_wrap=True)
        self.order=[]

    def fmt(self,**kw):
        return self.book.add_format({'font_name':'Noto Sans CJK SC','font_size':10,
                     'font_color':INK,'valign':'vcenter',**kw})

    def cell(self,kind,i,v):
        bg=PAPER if i%2 else '#FFFFFF'
        fg=INK
        if kind=='hit':
            if v in ('正确','通过','合格','已核'):
                fg,bg=TEAL,PALE
            elif v in ('错误','持平计错','未通过','漏发'):
                fg,bg=CORAL,'#FFECEC'
            elif v in ('缺测','缺附加行情','收据逾期','无收据'):
                fg,bg=AMBER,'#FFF2DB'
            else:
                fg=MUTED
        if kind==P:
            fg,bg=PETROL,('#E2F3F1' if i%2 else '#EFF9F7')
        key=(kind,bg,fg)
        if key not in self.formats:
            options=dict(bg_color=bg,font_color=fg,align='left' if kind==L else 'center',
                         bottom=1,bottom_color=RULE)
            if kind in FMT:
                options['num_format']=FMT[kind]
            if kind in (P,'hit'):
                options['bold']=True
            if kind==L:
                options['indent']=1
            if kind in (T,'ms','id','sha'):
                options.update(font_name='DejaVu Sans Mono',font_size=9)
            self.formats[key]=self.fmt(**options)
        return self.formats[key]

    def sheet(self,name,color):
        self.order.append(name)
        ws=self.book.add_worksheet(name)
        ws.hide_gridlines(2)
        ws.set_zoom(90)
        ws.set_tab_color(color)
        ws.set_landscape()
        ws.set_paper(9)
        ws.set_margins(.28,.28,.35,.46)
        ws.set_footer('&LV23  /  OKX  /  模拟研究   &R&P  /  &N')
        return ws

    def put(self,ws,y,items,kinds):
        require(len(items)==len(kinds),f'column mismatch {ws.name} {y}')
        ws.set_row(y,22)
        for j,(v,kind) in enumerate(zip(items,kinds)):
            fmt=self.cell(kind,y,v)
            if v is None:
                ws.write_blank(y,j,None,fmt)
            else:
                ws.write(y,j,v,fmt)

    def full(self,ws,y,x,text,style,height):
        ws.merge_range(y,0,y,x,text,style)
        ws.set_row(y,height)

    def table(self,name,caption,note,fields,rows,frozen=2,color=PETROL):
        ws=self.sheet(name,color)
        ws.fit_to_pages(2 if len(fields)>17 else 1,0)
        end=len(fields)-1
        self.full(ws,0,min(end,8),caption,self.title,38)
        self.full(ws,1,min(end,8),note,self.subtitle,40)
        ws.set_row(2,5)
        ws.set_row(3,36)
        kinds=[]
        for j,(text,width,kind) in enumerate(fields):
            ws.set_column(j,j,width)
            ws.write(3,j,text,self.col)
            kinds.append(kind)
        ws.freeze_panes(4,frozen)
        ws.repeat_rows(0,3)
        n=0
        for n,row in enumerate(rows,1):
            self.put(ws,3+n,row,kinds)
        ws.autofilter(3,0,3+n,end)
        ws.print_area(0,0,3+n,end)
        return n

    def intro(self):
        ws=self.sheet('核验结论',TEAL)
        ws.set_zoom(95)
        ws.set_portrait()
        ws.fit_to_pages(1,1)
        for i,w in enumerate([14,15,11,11,14,11,11,11,13]):
            ws.set_column(i,i,w)
        def stripe(y,text,fmt,height=27):
            self.full(ws,y,8,text,fmt,height)
        stripe(0,'V23    /    BTC 永续方向核验                                     OKX   ·   BTC-USDT-SWAP',self.title,43)
        stripe(1,'北京时间   2026-12-31 17:00 — 2027-01-01 15:00     ·     每五分钟一个位置     ·     均为研究机模拟签发',self.subtitle,31)
        stripe(2,'G3 候选    /    '+r.gate_summary(self.doc),self.badge if self.doc['outcome']['passed'] else self.alert,35)
        m=self.meta
        stripe(3,f"预定 {m['planned']} 组    |    已走过 {m['elapsed']}    |    合格签发 {m['issues']}    |    漏发 {m['missingIssues']}    |    缺候选输入 {m['missingInputs']}    |    已取相邻成交 {self.data['states'].get('verified',0):,} 对",self.note,29)
        stripe(4,'01    主判    /    晚 2 或 5 分钟起算，再持满 30 分钟',self.band)
        labels=['起点','模型','正确','已核','准确率','待核','缺测','观望','已表态']
        ws.write_row(5,0,labels,self.col)
        ws.set_row(5,24)
        kinds=[C,C,N,N,P,N,N,N,N]
        def write(y,term,clock,model,tag):
            item=self.doc['comparisons'][term][clock]['all'][model]
            self.put(ws,y,[tag,'G2 对照' if model=='g2' else 'G3 候选',
                     *[item[k] for k in ('correct','checked','accuracy','pending','missing','watch','calls')]],kinds)
        y=6
        for clock in ('delay2','delay5'):
            for model in ('g2','g3'):
                write(y,'30',clock,model,r.CLOCKS[clock])
                y+=1
        stripe(10,'两版各自表态的分母不同。请到「同批方向」查看共同表态时的结果。「预设门槛」逐项核对两档是否都通过。',self.note,36)
        stripe(11,'02    签发报价起算    /    30、45、60 分钟分别看',self.band)
        ws.write_row(12,0,['持有']+labels[1:],self.col)
        ws.set_row(12,24)
        y=13
        for h in r.TERMS:
            for method in ('g2','g3'):
                write(y,h,'display',method,h+' 分钟')
                y+=1
        stripe(19,'03    如何理解这些数字',self.band)
        texts=[
            '正确率只在已给方向且有完整成交证据的样本上计算。持平算错，观望、缺测与没有签发分开。分母为零时留空。',
            'D1 和 D7 是原始方向，G2 和 G3 会观望。上面统计各自的全部样本。可在「方向与基准」切换不重叠抽样，检查同批固定方向和趋势。',
            '这些是研究机首次签发的判断，未模拟用户手机撤回与离线。币安在该环境返回 HTTP 451，本次只能核验 OKX。',
            '从第五分钟到原终点还剩多少，见「延迟与剩余」。五分钟取样的最大价差带有事后信息，不能当成实际可兑现收益。',
            '「取价证据」保留目标时刻、相邻成交和核验取数时间。实际逐笔可晚至目标后 15 秒。金额为 USDT，1 bp 为 0.01%。',
            '本轮不足一天，多个方向的持有期重叠，结果不能外推为稳定胜率。仅作模拟研究，未下单。',
        ]
        for y,t in enumerate(texts,20):
            stripe(y,t,self.note if y%2==0 else self.subtitle,36)
        stripe(26,'证据截止  '+r.beijing(m['asOf']).isoformat(sep=' ',timespec='milliseconds')+'  北京时间    |    覆盖范围与计算口径见「阅读说明」',self.band,25)
        ws.freeze_panes(2,0)
        ws.print_area(0,0,26,8)

    def gates(self):
        gates=self.doc['outcome']
        rows=[]
        states={True:'通过',False:'未通过',None:'待到期'}
        by_delay=[r.gate_values(self.doc,c) for c in ('delay2','delay5')]
        for i,(name,desc) in enumerate(r.GATES):
            row=[i+1,desc]
            for j,c in enumerate(('delay2','delay5')):
                row+=[by_delay[j][i],states[gates[c]['tests'][name] if self.meta['final'] else None]]
            rows.append(row)
        fields=[('序号',8,N),('预先写明的条件',38,L),('晚 2 分钟',23,C),('结果',14,'hit'),
                ('晚 5 分钟',23,C),('结果',14,'hit')]
        self.table('预设门槛','主判    /    G3 延迟起算的 30 分钟方向',
                   '每个条件、两种延迟都要通过。基准取同批固定涨、固定跌、D1、过去一小时正向与反向的最高判对次数。达到条件也只支持延长验证。',
                   fields,rows,color=TEAL)

    def stats(self):
        for h in r.TERMS:
            for clock,name in r.CLOCKS.items():
                g=self.doc['comparisons'][h][clock]
                for scope,label in r.VIEW.items():
                    for method in r.METHODS:
                        yield [int(h),name,label,method.upper()],g[scope][method],g['intervals'],method

    def comparison(self):
        key=[('期限\n分钟',9,N),('起点',17,C),('样本',15,C),('模型',9,C)]
        fields=key+[(x,10,N) for x in ['有输入','缺输入','已表态','观望','正确','已核','待核','缺测']]
        fields+=[('准确率',14,P),('覆盖率',14,P),('核验率',14,P),('缺测下界',14,P),('缺测上界',14,P)]
        fields+=[(x,11,N) for x in ['判涨已核','判涨正确','判跌已核','判跌正确','固定涨对','固定跌对','D1 对','顺势对','逆势对']]
        fields+=[('区块低值',14,P),('区块高值',14,P),('有效重抽',12,N)]
        rows=[]
        for k,x,ci,m in self.stats():
            interval=ci.get(m,{}) if k[2]=='全部' else {}
            rows.append(k+[x[f] for f in ['available','absent','calls','watch','correct','checked','pending',
                          'missing','accuracy','coverage','verification','low','high']]+
                        [x['sides'][s][v] for s in ['long','short'] for v in ['n','correct']]+
                        [x['same'][s] for s in ['up','down','d1','trend','fade']]+
                        [interval.get(c) for c in ('low','high','usable')])
        self.table('方向与基准','各起点的方向    /    分母、覆盖与同批基准',
            '同批基准只看本行有表态、已核验的记录。缺测边界假设缺测全错或全对。区块范围只给 G2、G3 的全部样本。',
            fields,rows,4)
        fields=key+[('对照方',11,C),('共同\n已核',11,N),('本方对',11,N),('对照对',11,N),('改对',10,N),
                    ('改错',10,N),('净增\n正确',11,N),('准确率差',13,P),('方向分歧',12,N),
                    ('本方独有\n已核',14,N),('独有\n正确',11,N),('差值低值',14,P),('差值高值',14,P)]
        rows=[]
        for k,x,ci,m in self.stats():
            if m not in ('g2','g3'):
                continue
            for other in (['d1','d7','g2'] if m=='g3' else ['d1','d7']):
                pair=x['paired'][other]
                solo=x['exclusive'].get(other,{})
                interval=ci.get(m+'_minus_'+other,{}) if k[2]=='全部' else {}
                rows.append(k+[other.upper()]+[pair[f] for f in ['n','correct','comparator','corrected','broken','delta','gain','disagree']]+
                            [solo.get('n'),solo.get('correct'),interval.get('low'),interval.get('high')])
        self.table('同批方向','逐条配对    /    同时给出方向的比较',
                   '改对、改错均相对本行的对照方。独有只数本方表态、对照方明确观望且可核验的记录，不含缺源。准确率差按两者共同表态计算。',
                   fields,rows,4)
        fields=key+[('退出时间',15,C),('有取价',11,N),('费用齐全',11,N),('毛均值\nbp',13,B),
                    ('净均值\n扣 14 bp',14,B),('净均值\n扣 30 bp',14,B),('净正数\n扣 14 bp',14,N),
                    ('净正数\n扣 30 bp',14,N),('完整路径',12,N),('平均有利\nbp',13,B),
                    ('平均不利\n幅度 bp',13,B),('达到\n14 bp',11,N),('达到\n30 bp',11,N)]
        rows=[]
        for k,x,ci,m in self.stats():
            for rule,name in [('expiry','到期'),('fixed15','第 15 分钟')]:
                if rule=='fixed15' and k[1]!=r.CLOCKS['display']:
                    continue
                e=x['economics'][rule]
                path=x['economics']['path'] if rule=='expiry' and k[1]==r.CLOCKS['display'] else {}
                rows.append(k+[name]+[e[f] for f in ['n','priced','gross','net14','net30','profitable14','profitable30']]+
                            [path.get(f) for f in ['n','favourable','adverse','reach14','reach30']])
        self.table('途中与成本','模拟结果    /    以基点计，1 bp = 0.01%',
                   '净额扣预设双边摩擦与同所实际资金费率，资金时点用确认标记收盘价近似。完整路径只按签发报价每五分钟取样。最佳价差含事后信息。',
                   fields,rows,4)

    def patterns(self):
        rows=[]
        by_stage=[]
        matched=[]
        keys=[('期限\n分钟',10,N),('模型',10,C)]
        for h in r.TERMS:
            for m in r.METHODS:
                f=self.metrics[h][m]
                k=[int(h),m.upper()]
                c=f['consecutive']
                rows.append(k+[f['all'][name] for name in ['up','down','watch','absent']]+
                            [c[name] for name in ['n','bothCalled','sameSide','samePrice','sameId','repeatedPrice']]+
                            [f['longest'][d][v] for d in ['up','down','wrong'] for v in ['n','start','end']])
                for key,label,mapping in [('hour','签发前',r.BUCKETS),('realised','签发后',
                                        {'up':'实际上涨','down':'实际下跌','flat':'持平','unknown':'尚无终点'})]:
                    for code,tag in mapping.items():
                        v=f[key][code]
                        by_stage.append(k+[label,tag]+[v[name] for name in ['n','up','down','watch','absent','checked',
                                        'correct','opposed','opposedChecked','opposedCorrect']])
                pair=f['matched']
                matched.append(k+[pair['n'],*pair['correct'],pair['allCorrect'],pair['firstOnly']]+
                               [f['legs'][n] for n in ['n','correct','positive','correctSpent','early14Spent',
                                                       'firstLegBp','remainingBp']]+
                               [f['firstTouch'][n] for n in ['n','favourable','adverse','neither']])
        fields=keys+[(name,12,N) for name in ['判涨','判跌','观望','缺输入','相邻组对','两次表态','连续同向',
              '连续同价','连续同号','同向同价']]+[(a+'\n'+n,11,N) for a in ['连涨判','连跌判','连错'] for n in ['最多组','起始序号','结束序号']]
        self.table('连续方向','同向重复    /    有没有新的判断与成交',
                   '按相邻五分钟位置统计，价格相同不等于成交编号相同。连续同号指成交编号未变。并列取最早一段。观望或漏发中断连续方向，缺测中断连错。',
                   fields,rows)
        fields=keys+[('分组依据',15,C),('行情类型',27,L)]+[(name,12,N) for name in [
              '合格组','判涨','判跌','观望','缺输入','已核','正确','逆向判断','逆向已核','逆向正确']]
        self.table('行情与偏向','行情分组    /    是追涨杀跌，还是持续逆向',
                   '先看签发时已知的上小时走势，再按实际终点的涨跌查误判。逆向均与已知上小时方向比较。签发后分组不能作为预测输入。',fields,by_stage)
        fields=keys+[(name,13,N) for name in ['三档齐全','即时对','晚 2 分对','晚 5 分对','三档全对',
            '仅即时对','两段齐全','两段样本\n即时对','后段仍正','即时对\n后段非正','前段 ≥14 bp\n后段非正']]
        fields+=[('前段均值\nbp',13,B),('后段均值\nbp',13,B)]+[(name,13,N) for name in
                ['完整路径','先到\n+14 bp','先到\n−14 bp','均未达到']]
        self.table('延迟与剩余','时点敏感性    /    三档同批与第五分钟以后的空间',
                   '三档各持满期限。两段以签发后 5 分钟为界，后段只到原终点，两段按各自起价算未扣费变动。首次达到阈值只看离散样点。',fields,matched)

    def receipts(self):
        fields=[('序号',9,N),('收盘位置\n北京时间',26,T),('状态',13,'hit'),('签发时刻',26,T),('校准落盘',26,T),
                ('耗时\n秒',11,'secs'),('尝试次数',10,N),('起价\nUSDT',15,X),('起点编号',17,'id'),
                ('起点成交时间',26,T),('起点收到时间',26,T),('价龄\n毫秒',10,N),('上小时\nbp',12,B)]
        fields+=[(m.upper()+'\n'+h+' 分',11,C) for m in r.METHODS for h in r.TERMS]
        fields+=[('原件 SHA-256',75,'sha')]
        rows=[]
        for z in self.slots:
            head=[z['slot'],r.beijing(z['bar']),r.ISSUE_STATUS[z['status']]]
            if 'issued' not in z:
                rows.append(head+[None]*(len(fields)-3))
                continue
            i,t,px,received=z['quote']
            rows.append(head+[r.beijing(z['issued']),r.beijing(z['saved']),(z['issued']-z['bar'])/1000,
                              z['attempt'],px,i,r.beijing(t),r.beijing(received),z['issued']-t,z['hour']]+
                        [r.SIDE[c[m]] for m in r.METHODS for c in z['calls']]+[z['hash']])
        self.table('逐条签发','签发索引    /    全部 265 个预定位置',
            '时间均为北京时间，精确到毫秒。价龄为签发毫秒减去起点成交毫秒。缺源不补方向，保留每个位置。请按序号关联取价证据。',fields,rows,3,TEAL)

    def outcomes(self):
        fields=[('序号',8,N),('期限\n分钟',9,N),('起点',17,C),('错开\n入选',9,C),('签发',26,T),
                ('目标起点',26,T),('目标终点',26,T),('已核状态',12,'hit'),('起价',15,X),('终价',15,X),
                ('实际',10,C),('变动 bp',12,B),('起价编号',17,'id'),('终价编号',17,'id')]
        for m in r.METHODS:
            fields+=[(m.upper()+' 原判',12,C),(m.upper()+' 结果',13,'hit')]
        fields+=[('G2 依据',18,C),('G3 依据',18,C)]
        rows=[]
        for z in self.slots:
            if 'issued' not in z:
                continue
            for i,h in enumerate(r.TERMS):
                vote=z['calls'][i]
                for c,name in r.CLOCKS.items():
                    start=z['issued']+r.score.CLOCKS[c]*60000
                    a,b,actual,state=r.clocks(z,h,c)
                    move=(b[2]/a[2]-1)*10000 if actual is not None else None
                    rows.append([z['slot'],int(h),name,'是' if z['spaced'][i] else '否',r.beijing(z['issued']),
                                 r.beijing(start),r.beijing(start+int(h)*60000),r.VERDICTS[state],
                                 a[2] if a else None,b[2] if b else None,r.ACTUAL[actual],move,
                                 a[0] if a else None,b[0] if b else None]+
                         [v for m in r.METHODS for v in [r.SIDE[vote[m]],r.label(vote[m],actual,state)]]+
                         [r.REASON[vote[m+'Reason']] for m in ('g2','g3')])
        n=self.table('逐档核验','逐档结果    /    三个期限，四种起点',
                   '每组有 12 行，用同一原判核验，不能将这些行合计为独立样本。即时起价来自签发时的真实报价。变动为价格实际涨跌，尚未乘方向或扣费。',
                   fields,rows,3,TEAL)
        require(n==12*self.meta['issues'],'outcome length')

    def trades(self):
        fields=[('序号',9,N),('偏移\n分钟',10,N),('目标时间',26,T),('状态',11,'hit'),
                ('前笔编号',16,'id'),('前笔成交时间',26,T),('前笔价格',14,X),('首笔编号',16,'id'),
                ('首笔成交时间',26,T),('首笔价格',14,X),('迟到\n毫秒',10,N),('最后核到时间',26,T),
                ('失败次数',10,N),('证据 SHA-256',75,'sha')]
        def numeric(x,op):
            return op(x) if x else None
        rows=[]
        for z in csv.DictReader(StringIO(self.data['exports']['trades.csv'].decode('utf8'))):
            rows.append([int(z['slot']),int(z['offset']),r.beijing(z['target']),r.VERDICTS[z['status']],
                         *[numeric(z[k],op) for k,op in [('previous_id',int),('previous_ms',r.beijing),
                          ('previous_price',float),('trade_id',int),('trade_ms',r.beijing),
                          ('price',float),('lag_ms',int),('checked_ms',r.beijing)]],
                         int(z['lookup_failures']),z['proof_sha256'] or None])
        n=self.table('取价证据','相邻成交    /    每个合格原件的 18 个取价偏移',
                  '前一笔早于目标，后一笔为目标时刻或其后 15 秒内的首笔，两笔编号必须连续。偏移 0 为签发后首笔，可能与签发报价不同。',
                  fields,rows,2,TEAL)
        require(n==18*self.meta['issues'],'trade length')

    def guide(self):
        ws=self.sheet('阅读说明',MUTED)
        ws.set_column(0,0,22)
        ws.set_column(1,1,100)
        ws.fit_to_pages(1,1)
        self.full(ws,0,1,'口径说明    /    如何复核一条判断',self.title,40)
        a=self.data.get('external')
        proof=(f"有 {a['confirmed']}/{a['accepted']} 份合格原件的摘要早于各自最早终点。"
               if a else '临时副本尚未核完全部远端时间。')
        notes=[
         ('数据范围','只核验 OKX BTC-USDT-SWAP 真实逐笔。研究机原件按交易所时钟签发。未在手机产生候选信号。无币安成绩，未使用其他市场替代。'),
         ('从哪行开始','在「逐条签发」选定序号，核对报价、签发和落盘。然后在「逐档核验」按序号、期限和起点筛选，再到「取价证据」看终点两笔成交。'),
         ('签发与首笔','签发报价为签发时已见的同所报价。签发后首笔为同一目标毫秒的第一笔实际成交，其到期毫秒与签发报价相同。只改变起价。'),
         ('晚 2 分与晚 5 分','目标起点为签发加延迟，终点再加完整期限。比如晚 2 分钟考察 30 分钟，查取价偏移 2、32。实际成交晚到的毫秒不顺延终点。'),
         ('原判与筛选','D1 为原始方向，G2 用局部模型与 D1 或 D6 一致、并通过反向保护。D7 取即时和五分钟后起算的双头平均方向，G3 还要求同向、强度和反向保护。'),
         ('评价边界','签发即保留，未模拟手机盘中撤回或后台漏发。研究窗口只描述已给出的原判。观望不算正确，也不叫漏发。没有重跑模型补造信号。'),
         ('覆盖和缺测','覆盖率为已表态除以有输入，核验率为已核除以已表态。缺测下界、上界按已核加缺测重算。漏发和候选缺源计入总体输入检查。'),
         ('错开与重抽','按每个期限，从首组签发起，至少相隔期限加 15 秒再取下一份。观望和缺测占位。完整窗口按 24 个连续位置为循环区块，重抽一万次，列 2.5% 和 97.5% 分位。'),
         ('两种费用','14 bp 和 30 bp 都是双边总摩擦假设。跨越资金时点按同所 realizedRate 与已确认的标记收盘计价。缺少费率或标记时，净值留空或排除该项。'),
         ('中途空间','从签发起每 5 分钟取样，计入起点零变动和到期。有利与不利均为幅度。固定第 15 分钟退出单独计数，不把途中最优样点当利润。'),
         ('时间证据',proof+'GitHub 创建时间只给出摘要最晚到达时间，不证明手机可见。两套复核实现来自同一研究窗口。'),
         ('文件关系','配套 ZIP 中的 issues.tsv、trades.csv 和原始响应保留 UTC 毫秒。完整解压后可按 README.md 离线重算，工作簿是派生阅读版。'),
        ]
        for i,(k,v) in enumerate(notes,1):
            ws.write(i,0,k,self.band)
            ws.write(i,1,v,self.note if i%2 else self.subtitle)
            ws.set_row(i,49)
        ws.freeze_panes(1,1)
        ws.print_area(0,0,len(notes),1)

    def write(self):
        try:
            for method in [self.intro,self.gates,self.comparison,self.patterns,self.receipts,
                           self.outcomes,self.trades,self.guide]:
                method()
        finally:
            self.book.close()
        return self.order


def build(target,verified):
    require(not target.exists() and target.suffix=='.xlsx','new xlsx path required')
    return Book(target,verified).write()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('ledger','score','extra','output'):
        parser.add_argument(key,type=Path)
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--index',type=Path)
    args=parser.parse_args()
    data=evidence.validate(args.ledger,args.score,args.extra,preview=args.preview,index=args.index)
    print(build(args.output,data))
