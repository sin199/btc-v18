"""Offline, two-outcome price algebra. No account, sizing, or exchange calls."""
from math import isfinite


def rates(fee_bp=5, slip_bp=2):
    if not all(isfinite(x) and 0 <= x < 10000 for x in (fee_bp, slip_bp)):
        raise ValueError("invalid cost in basis points")
    return fee_bp/10000, slip_bp/10000


def price_limit(side, expected_exit, fee_bp=5, slip_bp=2):
    """Solve expected net == 0 for the reference BEFORE adverse slippage."""
    if side not in (-1, 1) or not isfinite(expected_exit) or expected_exit <= 0:
        raise ValueError("invalid direction or exit")
    f, h = rates(fee_bp, slip_bp)
    return expected_exit * ((side-f)*(1-side*h))/((side+f)*(1+side*h))


def quote(side, reference, favorable, unfavorable, p, fee_bp=5, slip_bp=2):
    """Outcomes are price levels fixed independently of the candidate entry."""
    if not all(isfinite(x) and x > 0 for x in (reference, favorable, unfavorable)):
        raise ValueError("prices must be positive")
    if side not in (-1, 1) or not 0 <= p <= 1 or side*(favorable-unfavorable) <= 0:
        raise ValueError("invalid scenario")
    expected = p*favorable+(1-p)*unfavorable
    bound = price_limit(side, expected, fee_bp, slip_bp)
    f, h = rates(fee_bp, slip_bp)
    numerator = (side+f)*(1+side*h)*reference/(1-side*h)/(side-f)-unfavorable
    required = numerator/(favorable-unfavorable)
    gap = side*(bound-reference)
    return dict(expected_exit=expected, bound=bound, gap=gap, room_bp=1e4*gap/reference,
                expected_bp=1e4*abs(side+f)*(1+side*h)*gap/reference,
                p_required=required, accepted=gap > 0)


def net_bp(side, entry, exit_price, fee_bp=5, slip_bp=2):
    """Per unit of unslipped notional, allowing arrays of same-venue rows."""
    f, h = rates(fee_bp, slip_bp)
    a = entry*(1+side*h)
    z = exit_price*(1-side*h)
    return 1e4*(side*(z-a)-f*(z+a))/entry
