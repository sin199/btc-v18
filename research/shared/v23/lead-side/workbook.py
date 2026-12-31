"""Chinese, static workbook from the locked tables. Validate every row on readback."""
from datetime import datetime
from pathlib import Path
import runpy
import sys
import pandas as pd
import xlsxwriter
from openpyxl import load_workbook

HERE = Path(__file__).resolve().parent
sheet = runpy.run_path(str(HERE.parent/'lead-clock/workbook.py'))['sheet']
NAMES = {'X':'X 现货与永续','P':'P 仅永续','G':'G 原方向','R':'R 原方向取反',
         'D1':'D1 同刻','F':'F 逆一小时','U':'U 恒多','D':'D 恒空'}
SIDES = {1:'多', -1:'空', 0:'全部'}


def create(out, dest):
    if dest.exists():
        raise FileExistsError(dest)
    data = pd.read_csv(out/'summary.csv')
    paths = pd.read_csv(out/'paths.csv')
    monthly = pd.read_csv(out/'month.csv')
    expected = {}
    with xlsxwriter.Workbook(dest, {'strings_to_formulas':False, 'strings_to_urls':False}) as book:
        book.set_properties({'title':'V23 LC02 同刻判断多空','author':'BTC Research',
                             'created':datetime(2026, 12, 30)})

        def tab(name, title, note, headers, rows):
            expected[name] = rows
            cols = [(h, int(w), k) for h, w, k in (v.split('/') for v in headers.split())]
            sheet(book, name, title, note, cols, rows)

        rows = []
        for (method, side), z in data[data.n > 0].groupby(['model', 'side'], sort=False):
            a, b = z.sort_values('lag').itertuples()
            rows.append([NAMES[method], SIDES[side], a.n, a.n/24, a.hits, b.hits,
                         a.hits/a.n, b.hits/b.n, a.both, a.joint, a.net14, b.net14])
        tab('方向对照', 'V23 LC02  /  同一批 614 条提醒，加入现货后仍未达到 70%',
            '币安 BTCUSDT 永续  ·  2024.12 至 2026.11 UTC  ·  快档延迟 2 分钟，慢档 5 分钟  ·  到达后 30 分钟判定方向  ·  净均值含资金费与双边 14 bp',
            '方法/20/ 方向/11/ 提醒/10/n 月均/11/m 快档对/12/n 慢档对/12/n 快档正确率/16/p 慢档正确率/16/p 两档都对/14/n 两档都严格/15/n 快档净bp/14/b 慢档净bp/14/b', rows)
        rows = []
        for r in pd.read_csv(out/'waves.csv').query('side == 0').itertuples():
            x = data[(data.model == r.model) & (data.lag == r.lag) & (data.side == 0)].iloc[0]
            rows.append([NAMES[r.model], r.lag, r.waves, r.caught, r.late, r.wrong, r.silent,
                         x.first_hits, x.strict, x.net14, x.net30])
        tab('覆盖与成本', '独立波段  /  同向后再区分送达是否已晚于波段起点',
            '按触线前 5 至 29 分钟匹配  ·  先触与严格按提醒自身的到达价起算  ·  末两列为两档成本下计资金费的每笔净均值，单位 bp',
            '方法/20/ 延迟分钟/13/n 波段数/12/n 同向/11/n 其中已晚/14/n 反向/11/n 无报/12/n 先触同向/14/n 严格成功/14/n 成本14bp/14/b 成本30bp/14/b', rows)
        rows = []
        for key, z in monthly.groupby('month'):
            a, b = z[z.model == 'X'].sort_values('lag').itertuples()
            g, h = z[z.model == 'G'].sort_values('lag').itertuples()
            rows.append([key, a.n, a.longs, a.shorts, a.hits/a.n, b.hits/b.n,
                         a.hits-g.hits, b.hits-h.hits, a.joint, a.net14, b.net14])
        tab('逐月', 'X  /  每月方向正确率与相对原方向的变化',
            '净变化按同批提醒，正值为比原方向多判对的条数  ·  严格成功要求两档均合格  ·  每笔净均值按双边合计 14 bp',
            'UTC月/15/ 提醒/11/n 多/11/n 空/11/n 快档正确率/16/p 慢档正确率/16/p 快档净变化/16/n 慢档净变化/16/n 严格成功/14/n 快档净bp/14/b 慢档净bp/14/b', rows)
        rows = []
        for t, z in paths.groupby('t'):
            a, b = z[z.model == 'X'].sort_values('lag').itertuples()
            g, h = z[z.model == 'G'].sort_values('lag').itertuples()
            rows.append([pd.Timestamp(t, unit='ms').to_pydatetime(), SIDES[g.side], SIDES[a.side],
                         '改判' if g.side != a.side else '相同', a.hit, b.hit, a.hit-g.hit,
                         b.hit-h.hit, a.strict, b.strict, a.joint, a.net14, b.net14])
        tab('逐条', 'X 对 G  /  在第四列筛选 21 次改判',
            '正确、严格均以 1 表示  ·  变化为 1 代表改对，−1 为改错  ·  严格要求送达前未动、送达后至少提前 300 秒、同向先触 20 bp 且末价对',
            '收盘UTC/24/t 原方向/11/ 新方向/11/ 是否改判/14/ 快档对/11/n 慢档对/11/n 快档变化/13/n 慢档变化/13/n 快档严格/13/n 慢档严格/13/n 两档严格/13/n 快档净bp/14/b 慢档净bp/14/b', rows)
    check = load_workbook(dest, read_only=True)
    for name, rows in expected.items():
        for got, want in zip(check[name].iter_rows(min_row=5, values_only=True), rows, strict=True):
            for a, b in zip(got, want, strict=True):
                assert a == b or abs(a-b) < 1e-10, (name, a, b)
    check.close()


if __name__ == '__main__':
    create(*map(Path, sys.argv[1:]))
