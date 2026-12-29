"""Build a dated Chinese summary from already verified results, without fitting or collecting."""
import argparse
import csv
import json
from pathlib import Path

from verify_d4 import H,CONTROLS,START,STEP,verify,check
from bias_d4 import analyze
from export_d4 import fmt,hits,pct,SIDE,LABELS,strong_comparison,coverage_note,pair_table,MAX_MISSED


def diff(value):
    return '—' if value is None else f'{value*100:+.2f}'


def strict_summary(r):
    names='、'.join(LABELS[k] for k in r['best']) or '—'
    return [hits(r['d4']),pct(r['d4']['accuracy']),r['d1']['correct'],r['d2']['correct'],
            r['d3']['correct'],names,r['d4']['correct']-r['gain']]


def strong_summary(r):
    compare=strong_comparison(r)
    counts=[r['strong_controls'][k]['correct'] if r['strong']['n'] else '—' for k in CONTROLS]
    return [hits(r['strong'])]+counts+[compare['gain'] if compare['best'] else '—',
                                      hits(r['strict']['strong']),hits(r['spaced']['strong'])]


def closed_days(asof,data,results):
    """Wait out even the final slot's maximum issuance and settlement delays."""
    size=86400000//STEP
    rows=[]
    for index in range(14):
        start=START+index*86400000
        end=start+(size-1)*STEP
        if asof<end+90000+max(H)*60000+15000:
            break
        day=[r for r in data if start<=int(r['bar'])<=end]
        for h in H:
            g=[r for r in day if r['horizon']==str(h)]
            q=results[str(h)]['days'][index]
            check([int(r['bar']) for r in g]==list(range(start,end+1,STEP)),'day grid')
            check(all(r['state'] in ('missed','missing','verified') for r in g),'open day')
            for k in ('missed','missing','verified'):
                check(q[k]==sum(r['state']==k for r in g),'day totals')
            early=[r for r in g if r['state']=='verified' and r['before_30']=='True']
            passed=sum(int(r['hit_d4']) for r in early)
            high=max(q[k]['correct'] for k in CONTROLS)
            best='、'.join(LABELS[k] for k in CONTROLS if q[k]['correct']==high)
            rows.append([fmt(start)[:10],h,hits(q['d4']),pct(q['d4']['accuracy']),
                         f"{passed}/{len(early)}" if early else '—',hits(q['strong']),
                         best if q['verified'] else '—',q['gain'] if q['verified'] else '—',
                         q['missed'],q['missing']])
    return rows


def describe(folder,components=False):
    verified=verify(folder)
    audit=json.loads((folder/'audit.json').read_text())
    check(all(audit[k]==v for k,v in verified.items()),'audit mismatch')
    payload=json.loads((folder/'summary.json').read_text())
    q=payload['results']
    full=q['60']
    head=audit['head']
    with (folder/'comparison.csv').open() as f:
        data=[r for r in csv.DictReader(f) if r['state']!='upcoming']
    issued=[r for r in data if r.get('issued') and r['horizon']=='60']
    check(issued,'nothing signed')
    checks=[r for r in issued if r.get('confirmed')]
    early=[r for r in checks if r['before_30']=='True']
    delay=[r for r in checks if r['before_30']!='True']
    margin=min((int(r['readback_lead_ms']) for r in early),default=None)
    events=audit['events']
    extras=audit['extra']
    result=[]
    def paragraph(text):
        result.extend([text,''])
    def table(cols,rows):
        def line(items):
            return '| '+' | '.join(str(k) for k in items)+' |'
        result.append(line(cols))
        result.append(line(['---']+['---:']*(len(cols)-1)))
        result.extend(line(r) for r in rows)
        result.append('')
    def each(func):
        return [[f'{h} 分钟']+func(q[str(h)]) for h in H]
    status='结束核验' if payload['finished'] else '阶段核验'
    paragraph(f'# V23 D4 · OKX BTC 永续方向{status}')
    blocked=full['missed']>MAX_MISSED
    if blocked:
        paragraph('**签发覆盖率不足，本轮无法通过验收。** 保留原定时间窗口。下表只描述已签发记录的方向表现，未签发时段的结果未知。')
    paragraph(f"截至北京时间 **{fmt(payload['asof'])}**，共签发 **{full['issued']}** 组，"
              f"漏发 {full['missed']} 组，未开始 {full['upcoming']} 组。"
              f"首条签发 {fmt(issued[0]['issued'])}，本表最后一条签发 {fmt(issued[-1]['issued'])}。")
    elapsed=full['issued']+full['missed']
    paragraph(f"已签发或已错过的 {elapsed} 个位置中，签发覆盖率为 **{pct(full['issued']/elapsed)}**。"
              f"其中 {len(early)} 组通过提前存证检查，占这 {elapsed} 个位置的 {pct(len(early)/elapsed)}。"
              "漏发不计入准确率。"+coverage_note(full['missed'],payload['finished']))
    paragraph('[离线核验页](V23-D4.html?raw=true) · [Excel](V23-D4.xlsx?raw=true) · '
              '[逐条 CSV](V23-D4.csv?raw=true) · [核验补充数据](supplement) · '
              f'[本批截止原件](https://github.com/sin199/btc-v18/tree/{head}/research/shared/v23/d4/window) · '
              '[提前登记的规则](../PLAN.md)')
    table(['期限','D4 对 / 已核验','准确率','待核验','到期缺测','强信号已发','强信号对 / 已核验','强信号准确率','强信号覆盖'],
          each(lambda r:[hits(r['d4']),pct(r['d4']['accuracy']),r['pending'],r['missing'],
                         r['strong_issued'],hits(r['strong']),pct(r['strong']['accuracy']),pct(r['strong_verified_share'])]))
    if not payload['finished']:
        stage='观察期尚未结束。' if blocked else '**观察期尚未结束，不判断达标。**'
        paragraph(stage+'60 分钟是主项。连续五分钟签发的方向共享后续行情，三期限也相互重叠。强信号已发数包括未到期记录，覆盖按已核验样本计算。空白分母用“—”表示。')
    else:
        paragraph('窗口结束。全量按预先登记的门槛逐项判定。强信号单列。三个期限和重叠样本不能合并计算独立试验次数。')
        table(['期限','领先区间（百分点）','全量值得复验','强信号达到 70%'],
              each(lambda r:[' 至 '.join(map(diff,r['interval'])) if r['interval'] else '—',
                             '是' if r['worthy_of_replication'] else '否',
                             '是' if r['strong_reaches_target'] else '否']))
    if full['missed']:
        issues={}
        with (folder/'events.csv').open() as f:
            for event in csv.DictReader(f):
                if event['phase']=='issue' and event['event'] not in ('written','skipped'):
                    issues.setdefault(event['bar'],[]).append(event)
        labels={'taker_volume_mismatch':'主动买卖合计量与同所成交量不符','taker_gap':'主动成交缺行',
                'taker_duplicate':'主动成交重复','taker_offset':'成交时间不符','taker_precision':'合约数量精度不符',
                'stale_or_future':'起价过期或时间超前','clock':'时钟异常','http':'行情接口异常',
                'other_rejected':'其他输入校验失败'}
        for k,label in [('index','指数'),('mark','标记价格'),('swap','永续')]:
            labels[k+'_duplicate_or_unconfirmed']=label+'行情重复或未确认'
            labels[k+'_gap']=label+'行情缺行'
        gaps=[]
        for r in data:
            if r['horizon']!='60' or r['state']!='missed':
                continue
            errors=issues.get(r['bar'],[])
            bar=int(r['bar'])
            if errors:
                last=errors[-1]
                gaps.append([bar,bar,1,len(errors),fmt(last['timestamp'])[11:],
                             labels.get(last['event'],'未分类')])
            elif gaps and gaps[-1][3]==0 and gaps[-1][1]+300000==bar:
                gaps[-1][1]=bar
                gaps[-1][2]+=1
            else:
                gaps.append([bar,bar,1,0,'—','无签发原件，未记录取数尝试'])
        paragraph('## 未签发位置')
        table(['北京时间起止','位置数','取数被拒次数','最后被拒时间','最后记录的原因'],
              [[fmt(a)[:16]+(' 至 '+fmt(b)[:16] if a!=b else ''),n,errors,ts,label]
               for a,b,n,errors,ts,label in gaps])
        paragraph('错过签发后不补发。若缺口集中在剧烈行情中，已核验样本可能低估困难时段的影响。')
    if delay:
        paragraph('## 只看提前存证原件')
        paragraph(f'全量另含 {len(delay)} 份未通过提前存证检查的原件。下表将其全部剔除，'
                  '各对照也使用相同的剩余时点。下方全量表仍按预先登记保留全部签发记录。')
        table(['期限','D4 对 / 已核验','准确率','D1 对','D2 对','D3 对','同批最强对照','对照正确'],
              each(lambda q:strict_summary(q['strict'])))
        table(['签发（北京）','批次','远端回读（北京）','迟于 30 分钟到期（秒）','缺 HTTP 凭据'],
              [[fmt(r['issued']),r['batch'],fmt(r['confirmed']),
                f"{-int(r['readback_lead_ms'])/1000:.3f}" if int(r['readback_lead_ms'])<=0 else '未迟到',
                '否' if r['http_date'] else '是'] for r in delay])
    paragraph('## 提前存证的判断中，D4 比对照多判对几次')
    table(['期限','对照','已核验','判断不同','改对','改错','均错且判断不同','净增正确','强信号分歧 / 已核验强信号'],
          pair_table(data,q))
    paragraph('只比较提前存证且已核验的相同时点。改对指仅 D4 正确，改错指仅对照正确，净增正确等于改对减改错。'
              '各方向均在签发时确定。上小时平价时逆势基准无方向，按预定规则计错，也记作与 D4 判断不同。'
              '最后一列只统计签发时 D4 标为强信号的判断。')
    paragraph('## 同一批成交上谁判对得更多')
    table(['期限','已核验','D1','D2','D3','D4','固定涨','固定跌','顺势','逆势','与最强对照差（百分点）'],
          each(lambda r:[r['verified']]+[r[k]['correct'] for k in ('d1','d2','d3','d4','up','down','trend','fade')]
               +[diff(r['gain_rate'])]))
    paragraph('上表中各模型与基准列均为正确数。起点、终点及分母一致。顺势以签发前最近一小时的收盘价变化为准，该小时平价时顺势和逆势均不得分。到期平价计错。')
    table(['期限','已签发涨 / 跌','上涨对 / 实际涨','上涨识别率','下跌对 / 实际跌','下跌识别率','到期平价'],
          each(lambda r:[f"{r['called_up']} / {r['called_down']}",hits(r['up_recall']),
                         pct(r['up_recall']['accuracy']),hits(r['down_recall']),pct(r['down_recall']['accuracy']),r['flat']]))
    table(['期限','非重叠对 / 总','非重叠准确率','提前存证对 / 总','延续时对 / 总','反转时对 / 总','D2/D3 分歧时 D4 对 / 总'],
          each(lambda r:[hits(r['spaced']['d4']),pct(r['spaced']['d4']['accuracy']),hits(r['strict']['d4']),
                         hits(r['regime']['continuation']['d4']),hits(r['regime']['reversal']['d4']),
                         hits(r['disagreement']['d4'])]))
    paragraph('非重叠样本先按签发时刻筛选，再核对结果。下一条不得早于上一条到期加 15 秒。延续和反转是对已核验行情的事后分类，平价不归入其中。')
    paragraph('## D4 发出强信号时，同一批对照判对多少')
    table(['期限','D4 对 / 已核验']+[LABELS[k] for k in CONTROLS]+['净增正确','提前存证对 / 总','非重叠对 / 总'],
          each(strong_summary))
    paragraph('只取签发时已标为 D4 强信号并且已核验的时点。各对照列为正确数，净增正确为 D4 正确数减去其中最高值。最后两列分别是 D4 强信号与提前存证、非重叠样本的交集。先按全部签发时间选出非重叠样本，再查看其中的强信号。')
    days=closed_days(payload['asof'],data,q)
    if days:
        paragraph('## 已全部到期的 24 小时段')
        paragraph('每段含北京时间当日 20:30 至次日 20:25 的 288 个位置，最后一个位置的 60 分钟核验时限结束后列入。净增正确按该日全部已核验样本与当天最强对照计算。总表使用截至快照时的累计正确数除以累计已核验数，包含尚未走完整段的已核验记录。')
        table(['起始日期','分钟','D4 对 / 总','准确率','提前存证对 / 总','强信号对 / 总','当日最强对照','净增正确','漏发','到期缺测'],days)
    paragraph('## 方向偏向检查')
    if components:
        paragraph('[查看这批原始分数如何形成](components.md) · [各签发位置的分项](direction-components.csv?raw=true)')
    bias=analyze(folder,q)
    paragraph('以下是补充诊断，只解释已发生的偏差，不改变评分或筛选规则。上小时走势按签发前的收盘价变化划分。分组只含已核验终点。')
    by_side=[]
    by_run=[]
    for h,r in bias.items():
        for k,name in (('up','涨'),('down','跌'),('flat','平')):
            g=r[k]
            if g['n']:
                by_side.append([f'{h} 分钟',name,g['n'],g['up'],g['actual_up'],g['wrong_up'],
                                g['wrong_down'],g['flat'],g['right']])
            if k=='flat':
                continue
            z=r['streak_'+k]
            if z['n']:
                by_run.append([f'{h} 分钟',name,z['n'],z['start'][5:16],z['end'][5:16],
                               f"{z['correct']}/{z['verified']}" if z['verified'] else '—'])
    table(['期限','上小时','已核验','判涨','实涨','判涨实跌','判跌实涨','到期平价','正确'],by_side)
    paragraph('再按签发时刻查看连续同向的最长一段。每个位置都是独立写入的新原件，漏发会中断连续计数。同长度只列最早一段。这些结果高度重叠，不能当作多次独立试验。')
    table(['期限','方向','连续签发','首次（北京）','末次（北京）','对 / 已核验'],by_run)
    paragraph('## 首条原件与证据')
    original=issued[0]
    paragraph(f"首条同所起点 **{float(original['price']):,.1f} USDT**，编号 {original['start_id']}，"
              f"成交时间 {fmt(original['start_t'])}，签发时价龄 {original['quote_age_ms']} 毫秒。"
              '按研究签发毫秒起算。无法由此证明用户在同一时刻已经看到页面。')
    rows=[]
    for r in data:
        if r['slot']!=original['slot']:
            continue
        v=r['state']=='verified'
        rows.append([r['horizon']+' 分钟',SIDE[int(r['d4'])],fmt(r['due'])[11:],
                     fmt(r['end_t'])[11:] if v else '—',r.get('end_price') or '—',
                     f"{r['previous_id']} → {r['end_id']}" if v else '—',
                     ('对' if int(r['hit_d4']) else '错') if v else '待核验' if r['state']=='pending' else '到期缺测'])
    table(['期限','D4','到期','到期首笔','到期价','相邻成交编号','结果'],rows)
    paragraph(f"共 {audit['batches']} 批，核对 {audit['published']} 份首次提交原件。"
              f"其中 {audit['early']} 份的 Git 时间、远端回读、HTTP 日期三项均在 30 分钟到期前。"
              + (f"提前存证子集的远端回读最少提前 {margin/1000:.3f} 秒。" if margin is not None else '')
              + '上述时间是核查线索，不能独立证明实际发布时间。')
    paragraph(f"初次取数受阻 {events['affected_bars']} 个位置，90 秒内恢复 {events['recovered']} 个。"
              f"额外按成交编号复查 {extras['verified_pages']} 个成交页，未取得 {len(extras['missing_pages'])} 个。"
              '签发后首笔起价的敏感性检查只计取得该成交的记录，不改主表。')
    table(['期限','可重核','原起点正确','签发后首价正确','改变对错'],
          [[f'{h} 分钟']+[extras['post_issue'][str(h)][k] for k in ('n','correct','post_issue_correct','changed')] for h in H])
    paragraph('本次记录只用于研究方向准确性。未接入账户，未切换生产页面。'
              '核验口径和离线复算方法见[说明](../README.md)。')
    return '\n'.join(result)


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('out',type=Path)
    ap.add_argument('--components',action='store_true',help='link the separately generated component files')
    opts=ap.parse_args()
    with opts.out.open('x',encoding='utf-8') as f:
        f.write(describe(opts.folder,opts.components))
