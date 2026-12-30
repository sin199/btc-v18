"""Integer opportunity bounds on maintaining one common sign for both delivery clocks."""
from fractions import Fraction


def limit(fast, slow, left, right):
    fixed_a = fixed_b = conflicts = flex = n_a = n_b = 0
    for a, b, x, y in zip(fast, slow, left, right, strict=True):
        n_a += int(a != 0)
        n_b += int(b != 0)
        permitted = {int(x), int(y)}-{0}
        flex += int(len(permitted) == 2)
        if len(permitted) == 2 and a*b < 0:
            conflicts += 1
        else:
            fixed_a += int(a in permitted)
            fixed_b += int(b in permitted)
    if not n_a or not n_b:
        raise ValueError("empty first-touch denominator")
    need_a, need_b = (7*n_a+9)//10, (7*n_b+9)//10
    rates = []
    gaps = []
    for i in range(conflicts+1):
        p, q = fixed_a+i, fixed_b+conflicts-i
        rates.append(min(Fraction(p, n_a), Fraction(q, n_b)))
        gaps.append(max(0, need_a-p)+max(0, need_b-q))
    best = max(rates)
    return dict(flexible=flex, conflicts=conflicts, n2=n_a, n5=n_b, fixed2=fixed_a, fixed5=fixed_b,
                need2=need_a, need5=need_b, min_missing=min(gaps), possible_70=int(min(gaps) == 0),
                upper_num=best.numerator, upper_den=best.denominator, upper_rate=float(best))
