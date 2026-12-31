"""Independent replay of the complete V23 price and funding observations."""

import math
import re
from decimal import Context, Decimal, DecimalException, localcontext
from itertools import product


def _integer(row, field):
    value = row.get(field)
    if not isinstance(value, str) or not re.fullmatch(r"[+-]?[0-9]+", value):
        raise ValueError(f"invalid integer in {field}")
    return int(value)


def _funding(row):
    value = row.get("funding")
    if not isinstance(value, str) or not re.fullmatch(
        r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", value
    ):
        raise ValueError("invalid funding")
    return Decimal(value)


def recount(locked: list[dict[str, str]], observed: list[dict[str, str]]) -> dict:
    """Rebuild hits and mean net bp from signed moves, ignoring reported outcomes."""
    if not isinstance(locked, list) or not locked or not isinstance(observed, list):
        raise ValueError("expected a nonempty lock list and an observation list")

    arms, delays = ("A", "B"), (2, 5)
    pending = {}
    for row in locked:
        if not isinstance(row, dict):
            raise ValueError("invalid lock row")
        t = _integer(row, "t")
        for field in ("decision", "baseline_decision", "feature_end", "train_last", "train_cut"):
            _integer(row, field)
        if (t, "A", 2) in pending:
            raise ValueError(f"duplicate lock at {t}")
        for arm, field in (("A", "side"), ("B", "baseline_side")):
            side = _integer(row, field)
            if side not in (-1, 1):
                raise ValueError(f"invalid {field} at {t}")
            for delay in delays:
                pending[t, arm, delay] = side

    totals = {
        f"{arm}/{delay}/{group}": (0, 0, Decimal(0))
        for arm, delay, group in product(arms, delays, ("all", "long", "short"))
    }
    try:
        with localcontext(Context(prec=50)):
            for row in observed:
                if not isinstance(row, dict):
                    raise ValueError("invalid observation row")
                t, arm, delay = _integer(row, "t"), row.get("arm"), _integer(row, "delay")
                if arm not in arms or delay not in delays:
                    raise ValueError(f"invalid arm or delay at {t}")
                side = pending.pop((t, arm, delay), None)
                if side is None:
                    raise ValueError(f"unknown or repeated observation {(t, arm, delay)}")
                entry, exit_price = _integer(row, "entry"), _integer(row, "exit")
                if min(entry, exit_price) <= 0:
                    raise ValueError(f"nonpositive price at {t}")
                move = side * (exit_price - entry)
                before_cost = Decimal(move * 10_000) / entry - _funding(row)
                for group in ("all", "long" if side == 1 else "short"):
                    key = f"{arm}/{delay}/{group}"
                    n, hits, total = totals[key]
                    totals[key] = n + 1, hits + (move > 0), total + before_cost

            if pending:
                raise ValueError(f"missing observation {next(iter(pending))}")
            result = {}
            for key, (n, hits, total) in totals.items():
                mean = total / n if n else None
                if n and not math.isfinite(float(mean)):
                    raise ValueError(f"unrepresentable mean for {key}")
                result[key] = {
                    "n": n, "hits": hits,
                    "net14": float(mean - 14) if n else None,
                    "net30": float(mean - 30) if n else None,
                }
            return result
    except DecimalException as exc:
        raise ValueError("invalid decimal arithmetic") from exc
