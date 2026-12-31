"""A filterable row per scheduled close, including blanks. No market requests or fitting."""
import csv
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path

from field_audit import GRID, TERMS, fee, require
from verify_window import verify_files

HERE = Path(__file__).resolve().parent
CSV_NAME = '逐格核对.csv'
ZONE = timezone(timedelta(hours=8))
SIDE = {-1: '空', 0: '观望', 1: '多'}
GRADE = ['低于50分位', '50至80分位', '80至90分位', '90至98分位', '前2%']
GROUP = dict(quiet='观望', select='精选', weak='偏弱', aligned='同向', split='分歧')
GUARD = dict(agree='通过', quote='起价逆向', trend='价格保护', split='模型不一致')
REASON = dict(strength='强度未达前2%', alignment='45分钟不同向', spacing='尚在冷却',
              quota='额度用完', guard='G2未确认', admitted='符合候选条件')
PLAN = dict(wait_stop='等待时触线', deviation='开盘超出价带', guard_touch='逆向撤销',
            open_stop='开盘失效', missing='缺测', unproven='缺开盘前回执',
            opening_mismatch='开盘价不符', filled='模拟入场')
NAMES = (('c1', 'C1'), ('original', '原版'), ('q1', 'Q1'))
HEAD = ['序号', '收盘时刻（北京时间）', '签发状态', '起价', 'C1入场筛选'] + [
    name + '模拟计划' for _, name in NAMES]
CALL = ['G2方向', 'G2保护', 'C1强度', 'C1分组', '精选方向', '到期价', '实际涨跌',
        'G2命中', '精选命中', 'G2方向扣费变动(bp)', '结算时刻', '结算成交编号']
TAIL = ['签发时刻', '起价成交时刻', '起价成交编号', 'GitHub推送秒', '早于最短到期',
        '早于下次开盘', '批次序号', '批次提交']
COLUMNS = HEAD + [str(h)+'分'+s for h in TERMS for s in CALL] + TAIL


def clock(ms):
    return '' if ms is None else datetime.fromtimestamp(ms/1000, ZONE).isoformat(
        sep=' ', timespec='milliseconds')[:23]


def direction(row, call):
    side, outcome = call['g2'], call['truth']
    selected = call['group'] == 'select'
    scored = side != 0 and outcome is not None
    hit = int(side == outcome) if scored else ''
    net = format(fee(side, row['price'], call['end_price']), '.6f') if scored else ''
    return [SIDE[side], GUARD[call['reason']], GRADE[call['level']], GROUP[call['group']],
            SIDE[side] if selected else '', call['end_price'],
            {-1: '跌', 0: '平', 1: '涨', None: ''}[outcome], hit, hit if selected else '',
            net, clock(call['end']), call['end_id']]


def render(field):
    require(field['partial'] is False and [r['t'] for r in field['observations']] == list(GRID),
            'only a closed window can be exported')
    plans = {(p['t'], p['model']): SIDE[p['side']]+'向 · '+PLAN[p['status']] for p in field['plans']}
    require(len(plans) == len(field['plans']), 'duplicate plan')
    stream = StringIO(newline='')
    out = csv.writer(stream, lineterminator='\r\n')
    out.writerow(COLUMNS)
    for i, r in enumerate(field['observations'], 1):
        b = field['batches'][r['batch']-1]
        values = [i, clock(r['t'])]
        if r.get('missing'):
            values += ['缺测'] + ['']*(len(COLUMNS)-5)
        else:
            values += ['已签发', r['price'], REASON[r['tag']]]
            values += [plans.get((r['t'], name), '无') for name, _ in NAMES]
            for call in r['calls']:
                values.extend(direction(r, call))
            values += [clock(r['issued']), clock(r['quoted']), r['trade'], clock(b['push'])[:19],
                       '是' if r['timely'] else '否', '是' if r['before'] else '否']
        values += [r['batch'], b['commit']]
        require(len(values) == len(COLUMNS), 'unexpected column count')
        out.writerow(values)
    return stream.getvalue().encode('utf-8-sig')


if __name__ == '__main__':
    field, _ = verify_files(HERE/'new-window')
    require(render(field) == (HERE/CSV_NAME).read_bytes(), 'CSV mismatch')
    print('Verified', len(GRID), 'rows including missing slots at', field['tip'])
