"""Frozen V22-10 paired scorecard. No I/O, fitting, or market access."""
from dataclasses import dataclass
from decimal import Decimal
from itertools import groupby
from math import fsum

import numpy as np


DAYS = 56
SLOTS = 24 * DAYS
REGIMES = {
    "TREND_EXPAND": "趋势扩张", "TREND_CONTRACT": "趋势收缩",
    "RANGE_EXPAND": "震荡扩张", "RANGE_CONTRACT": "震荡收缩",
}


@dataclass(frozen=True)
class Bet:
    p: float
    side: int
    hit: bool
    net: Decimal
    active: bool


@dataclass(frozen=True)
class Pair:
    day: int
    move: int
    large: bool
    alarm: bool
    regime: str
    a: Bet
    b: Bet


def _pair(i, r):
    entry, exit_price = Decimal(r["entry"]), Decimal(r["exit"])
    if not all(p.is_finite() and p > 0 for p in (entry, exit_price)):
        raise ValueError("Invalid settlement price")
    change = 10000 * (exit_price - entry)
    fee = 7 * (entry + exit_price)
    move = int(change > 0) - int(change < 0)
    if r["regime"] not in REGIMES or not isinstance(r["alarm"], bool):
        raise ValueError("Invalid regime or alarm")

    def bet(key):
        p, side = float(r["p" + key]), r[key]
        if not 0 <= p <= 1 or side != (1 if p >= .5 else -1):
            raise ValueError("Invalid probability or direction")
        active = r["alarm"] and max(p, 1 - p) >= .55
        return Bet(p, side, move == side, (side * change - fee) / entry, active)

    a, b = bet("a"), bet("b")
    if "signal" in r and r["signal"] != (b.side if b.active else 0):
        raise ValueError("Inconsistent B signal")
    return Pair(i // 24, move, abs(change) >= 14 * entry, r["alarm"], r["regime"], a, b)


def _auc(labels):
    """P(up score > down score) + half the probability of a tie."""
    pos = neg = twice = 0
    for _, group in groupby(sorted(labels), key=lambda t: t[0]):
        values = [v for _, v in group]
        ups = sum(values)
        downs = len(values) - ups
        twice += ups * (2 * neg + downs)
        pos += ups
        neg += downs
    return twice / (2 * pos * neg) if pos and neg else None


@dataclass(frozen=True)
class Summary:
    n: int
    hits: int
    wins: int
    mean: Decimal | None
    pf: Decimal | None
    auc: float | None
    brier: float | None


def _summary(pairs, key, selected=False):
    rows = [(getattr(r, key), r.move) for r in pairs]
    if selected:
        rows = [(bet, move) for bet, move in rows if bet.active]
    n = len(rows)
    labels = [(b.p, int(move > 0)) for b, move in rows if move]
    gain = sum((b.net for b, _ in rows if b.net > 0), Decimal(0))
    loss = sum((-b.net for b, _ in rows if b.net < 0), Decimal(0))
    pf = gain / loss if loss else (Decimal("Infinity") if gain else None)
    brier = fsum((p - y)**2 for p, y in labels) / len(labels) if labels else None
    return Summary(n, sum(b.hit for b, _ in rows), sum(b.net > 0 for b, _ in rows),
                   (gain-loss)/n if n else None, pf, _auc(labels), brier)


def _interval(num, den):
    valid = den > 0
    count = int(valid.sum())
    bounds = np.quantile(num[valid] / den[valid], [.025, .975]) if count >= 9900 else None
    return bounds, count


def _bootstrap(pairs):
    # Retain empty calendar days and weight by resampled observations, not day means.
    daily = np.zeros((DAYS, 5))
    for r in pairs:
        daily[r.day] += (1, r.b.hit - r.a.hit, r.b.hit, r.b.active,
                         float(r.b.net) if r.b.active else 0.)
    starts = np.random.default_rng(2210).integers(DAYS, size=(10000, 8))
    days = (starts[:, :, None] + np.arange(7)) % DAYS
    n, diff, hits, active, net = daily[days].sum(axis=(1, 2)).T
    return _interval(diff, n), _interval(hits, n), _interval(net, active)


def _direction(b, disagreements, baseline, diff_ci, hit_ci):
    if (b.n < 1277 or disagreements < 100 or b.auc is None
            or diff_ci is None or hit_ci is None):
        return "证据不足"
    if diff_ci[0] > 0 and b.hits * 100 >= 55 * b.n and b.auc >= .55 and b.hits > baseline:
        return "通过"
    return "未通过"


def _economics(b, net_ci):
    if b.n < 200 or b.pf is None or net_ci is None:
        return "证据不足"
    if b.hits * 100 >= 55 * b.n and net_ci[0] > 0 and b.pf >= Decimal("1.2"):
        return "通过"
    return "未通过"


def _rate(hits, n):
    return f"{hits}/{n}（{hits/n:.2%}）" if n else "—"


def _num(x):
    if x is None:
        return "—"
    return "∞" if x == float("inf") else f"{x:.4f}"


def _line(name, s):
    return (f"|{name}|{s.n}|{_rate(s.hits, s.n)}|{_rate(s.wins, s.n)}|"
            f"{_num(s.mean)}|{_num(s.pf)}|{_num(s.auc)}|{_num(s.brier)}|")


def render(rows, final=False):
    """One row per elapsed slot in time order, including missing settlements."""
    total = len(rows)
    if total > SLOTS:
        raise ValueError("More than 1,344 slots")
    pairs = [_pair(i, r) for i, r in enumerate(rows) if r["state"] == "SCORED"]
    n = len(pairs)
    missing = total - n
    a, b = (_summary(pairs, key) for key in ("a", "b"))
    sa, sb = (_summary(pairs, key, True) for key in ("a", "b"))
    up = sum(r.move > 0 for r in pairs)
    down = sum(r.move < 0 for r in pairs)
    fixed = sum(r.b.hit and not r.a.hit for r in pairs)
    broken = sum(r.a.hit and not r.b.hit for r in pairs)
    both = sum(r.a.active and r.b.active for r in pairs)
    alarms = sum(r.alarm for r in pairs)
    large = sum(r.large for r in pairs)
    detected = sum(r.alarm and r.large for r in pairs)
    effect = f"{100*(fixed-broken)/n:+.3f} 个百分点" if n else "—"
    table = ["|组别|结算|方向命中|费后盈利|净均值 bp|盈利因子|AUC|Brier|",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    out = [
        "## 全时点方向", "",
        f"已到期 {total}/{SLOTS} 格，共同结算覆盖 {_rate(n, total)}，缺测 {missing} 格。",
        f"B 相对 A 改对 {fixed} 次，改错 {broken} 次，非平价分歧 {fixed+broken} 次。"
        f"配对方向胜率差为 {effect}。", "",
        *table, _line("A", a), _line("B", b), "",
        f"同样本恒涨 {_rate(up, n)}，恒跌 {_rate(down, n)}。平价 {n-up-down} 次，两组均算错。",
        f"AUC 和 Brier 剔除平价。全时点恒报 0.5 的 AUC 为 {'0.5000' if up and down else '—'}，"
        f"Brier 为 {'0.2500' if up+down else '—'}。破折号表示无法计算。",
    ]
    if total:
        out += ["", f"若到期缺测全部算错或全部算对，方向胜率界限为 A {a.hits/total:.2%} 至 "
                f"{(a.hits+missing)/total:.2%}，B {b.hits/total:.2%} 至 {(b.hits+missing)/total:.2%}。"
                f"按每格最多相差一票，配对差界限为 {100*(fixed-broken-missing)/total:+.3f} 至 "
                f"{100*(fixed-broken+missing)/total:+.3f} 个百分点。"]
    out += [
        "", "## 启动预警与市场状态", "",
        f"以绝对变化至少 14 bp 为目标，共 {large} 次，预警 {alarms} 次。"
        f"捕获率 {_rate(detected, large)}，虚警占预警比例 {_rate(alarms-detected, alarms)}。", "",
        "|市场状态（仅描述）|共同结算|A 方向命中|B 方向命中|", "|---|---:|---:|---:|",
    ]
    for key, name in REGIMES.items():
        group = [r for r in pairs if r.regime == key]
        m = len(group)
        out.append(f"|{name}|{m}|{_rate(sum(r.a.hit for r in group), m)}|"
                   f"{_rate(sum(r.b.hit for r in group), m)}|")
    out += [
        "", "## 各自入选的模拟信号", "",
        f"共同入选 {both} 次，只 A {sa.n-both} 次，只 B {sb.n-both} 次。"
        "两组分别在预警且本组方向概率达到 55% 时参与。入选时点不同，不能据此判定增益。", "",
        *table, _line("A 信号", sa), _line("B 信号", sb), "",
        "每侧按成交名义金额扣 7 bp。盈利因子为净盈利之和除以净亏损总额的绝对值。"
        "只有盈利而无亏损时记 ∞，全零时无定义。",
    ]
    if final and total == SLOTS:
        diff, rate, net = _bootstrap(pairs)
        out += ["", "## 期末复核", "",
                f"方向主检验为**{_direction(b, fixed+broken, max(up, down), diff[0], rate[0])}**。"
                f"B 信号经济门槛为**{_economics(sb, net[0])}**。两项单独判定。", "",
                "|指标|双侧 95% 分位区间|有效重抽|", "|---|---:|---:|"]
        for title, (bounds, count), scale in (
                ("B 减 A 方向胜率差（百分点）", diff, 100),
                ("B 全时点方向胜率（%）", rate, 100),
                ("B 信号净均值（bp）", net, 1)):
            ci = "证据不足" if bounds is None else f"[{bounds[0]*scale:.4f}, {bounds[1]*scale:.4f}]"
            out.append(f"|{title}|{ci}|{count}/10000|")
        out += ["", "按连续研究日循环抽取 8 个七日块，重复 10,000 次。有效重抽不足 9,900 次不报区间。"
                "全窗只有八周，区间仅近似反映不确定性。"]
    else:
        out += ["", "尚未终评。仅记录已到期样本，不提前判胜。"]
    return "\n".join(out) + "\n"
