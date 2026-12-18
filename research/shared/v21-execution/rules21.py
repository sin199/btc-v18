"""V21 execution rules in integer ticks, with no access to future outcome labels."""
from dataclasses import dataclass

ENTRIES = ('Direct', 'Pullback', 'Breakout')
EXITS = ('Hold', 'Fixed', 'Stop', 'Box', 'Lock', 'Trail', 'Runner')


def risk(bars, i):
    if i < 14:
        raise ValueError('Need the previous close and fourteen complete bars')
    total = 0
    for j in range(i - 13, i + 1):
        _, high, low, _ = bars[j]
        previous = bars[j-1][3]
        total += max(high, previous) - min(low, previous)
    return max((3*total + 27)//28, (3*bars[i][3] + 999)//1000)


def confirmation(bars, i, side, distance, rule):
    """Return the decision bar and trigger price, before the execution delay."""
    if rule == 'Direct':
        return i, None
    direction = side if rule == 'Breakout' else -side
    trigger = bars[i][3] + direction*((distance+1)//2)
    for j in range(i+1, i+4):
        if direction*(bars[j][3] - trigger) >= 0:
            return j, trigger
    return None, trigger


def breakeven(price, side):
    # Solve the round-trip cost equation and round toward net profit.
    numerator = price * (10000 + side*2) * (10000 + side*5)
    denominator = (10000 - side*2) * (10000 - side*5)
    return (numerator + (denominator-1 if side == 1 else 0)) // denominator


def levels(price, side, distance, rule):
    if rule == 'Hold':
        return None, None
    if rule == 'Fixed':
        return price - side*((price+399)//400), price + side*((price+199)//200)
    cap = price + side*2*distance if rule in ('Box', 'Lock', 'Trail') else None
    return price - side*distance, cap


def adjust(rule, gain, distance, price, side, stop, floor):
    """Use a completed five-minute bar only. The new level starts next bar."""
    if rule not in ('Lock', 'Trail', 'Runner') or gain < distance:
        return stop
    protect = max(side*floor, side*stop)
    if rule != 'Lock':
        tight = rule == 'Runner' and gain >= 2*distance
        giveback = (distance+1)//2 if tight else distance
        protect = max(protect, side*price + gain - giveback)
    return side*protect


@dataclass(frozen=True)
class Touch:
    price: int
    minute: int
    width: int
    target: bool
    double: bool
    gap: bool


def first_touch(block, side, stop, cap, favorable):
    """Within the narrowest available interval examine the open before extrema."""
    width = 5 // len(block)
    for m, (opened, high, low, _) in enumerate(block):
        offset = m * width
        if side*(opened-stop) <= 0:
            return Touch(opened, offset, 0, False, False, opened != stop)
        if cap is not None and side*(opened-cap) >= 0:
            return Touch(cap, offset, 0, True, False, opened != cap)
        down, up = (low, high) if side == 1 else (high, low)
        loss = side*(down-stop) <= 0
        win = cap is not None and side*(up-cap) >= 0
        if loss or win:
            take = win and (not loss or favorable)
            return Touch(cap if take else stop, offset, width, take, loss and win, False)
    raise AssertionError('Minute path does not reproduce the five-minute touch')


def simulate(bars, tape, i, start, side, distance, rule, favorable=False, *, horizon=12):
    """Return one ledger row and all changes to the stop, in ticks and bar indices."""
    end = i + horizon
    if not i < start <= end:
        raise ValueError('Entry must be after the signal and before expiry')
    price = bars[start][0]
    stop, cap = levels(price, side, distance, rule)
    floor = breakeven(price, side)
    out = dict(start=start, entry=price, initial=stop, target=cap, be=floor,
               fallback=0, dual_bar=False, double=False, gap=False)
    changes = []
    gain = 0
    reason = 'initial'
    if stop is not None:
        for j in range(start, end+1):
            _, high, low, _ = bars[j]
            down, up = (low, high) if side == 1 else (high, low)
            loss = side*(down-stop) <= 0
            win = cap is not None and side*(up-cap) >= 0
            block = tape.get(j)
            if block is None:
                out['fallback'] += 1
            if loss or win:
                hit = first_touch(block or [bars[j]], side, stop, cap, favorable)
                out.update(exit_i=j, offset=hit.minute, width=hit.width, exit_price=hit.price,
                           stop=stop, reason='target' if hit.target else reason,
                           dual_bar=loss and win, double=hit.double, gap=hit.gap)
                return out, changes
            if j < end:
                gain = max(gain, side*(up-price))
                new = adjust(rule, gain, distance, price, side, stop, floor)
                if new != stop:
                    assert side*(new-stop) > 0
                    stop = new
                    reason = 'breakeven' if stop == floor else 'trail'
                    if rule == 'Runner' and gain >= 2*distance:
                        reason = 'profit'
                    changes.append((j+1, price+side*gain, stop, reason))
    out.update(exit_i=end, offset=5, width=0, exit_price=bars[end][3],
               stop=stop, reason='expiry')
    return out, changes
