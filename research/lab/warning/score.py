"""Independent historical warning evaluator: no prediction direction in timing matching."""
from collections import Counter, defaultdict, deque
from dataclasses import asdict, dataclass
from math import isfinite
from statistics import median

F = 300_000
MINUTE = 60_000
DAY = 86_400_000
SCHEMA = "btc-lab/warning-v1"
EPS = 1e-12


def require(test, message):
    if not test:
        raise ValueError(message)


def rate(n, d):
    return n / d if d else None


def ge(price, anchor, side, bp):
    return side * (price / anchor - 1) >= bp / 10_000 - EPS


def valid_bar(b, volume=True):
    if not isinstance(b, dict):
        return False
    fields = ("o", "h", "l", "c") + (("v",) if volume else ())
    if not all(type(b.get(k)) in (int, float) and isfinite(b[k]) and b[k] > 0
               for k in fields):
        return False
    return b["l"] <= min(b["o"], b["c"]) <= max(b["o"], b["c"]) <= b["h"]


@dataclass(frozen=True)
class Policy:
    # One per four-hour UTC block and six subsequent bars silent, as in OC-01.
    block_ms: int = 4 * 60 * MINUTE
    per_block: int = 1
    cooldown_bars: int = 6
    receipt_mode: str = "simulated"
    delay_ms: int = 15_000
    min_lead_ms: int = 600_000
    expiry_ms: int = 90_000

    def __post_init__(self):
        for k, v in asdict(self).items():
            if k != "receipt_mode":
                require(type(v) is int, "policy integers required")
        require(0 < self.block_ms <= DAY and self.block_ms % F == 0
                and DAY % self.block_ms == 0, "UTC block must divide day")
        require(0 < self.per_block <= self.block_ms // F, "invalid block budget")
        require(0 <= self.cooldown_bars <= 288, "invalid cooldown")
        require(self.receipt_mode in ("simulated", "recorded"), "receipt mode")
        require(0 <= self.delay_ms and 0 < self.expiry_ms <= F
                and 0 <= self.min_lead_ms <= 12 * F, "invalid time policy")
        require(self.receipt_mode != "recorded" or self.delay_ms == 0,
                "recorded receipt mode requires delay_ms=0")


def minute_groups(rows):
    """Index final minute OHLC. Duplicate keys fail; incomplete/mismatch is audited later."""
    groups = defaultdict(dict)
    for r in rows:
        t, v, parent = r.get("t"), r.get("venue"), r.get("bar_ms")
        require(v in ("bn", "okx") and type(t) is int and t % MINUTE == 0
                and type(parent) is int and parent == t // F * F, "invalid minute key")
        require(valid_bar(r, volume=False) and ("v" not in r or valid_bar(r)), "invalid minute OHLC/volume")
        require(r.get("confirmed", True) is True, "unconfirmed minute")
        require(t not in groups[v, parent], "duplicate minute")
        groups[v, parent][t] = r
    return groups


def refine(venue, t, bar, minutes):
    """Only use a contiguous set whose aggregate OHLC exactly agrees with the parent."""
    group = minutes.get((venue, t), {})
    if not group:
        return None, "not_supplied"
    expected = list(range(t, t + F, MINUTE))
    if sorted(group) != expected:
        return None, "incomplete"
    x = [group[i] for i in expected]
    if (x[0]["o"], max(r["h"] for r in x), min(r["l"] for r in x), x[-1]["c"]) != (
            bar["o"], bar["h"], bar["l"], bar["c"]):
        return None, "ohlc_mismatch"
    return x, "verified"


def touched(bar, p, closes=False):
    up = ge(bar["c" if closes else "h"], p, 1, 25)
    down = ge(bar["c" if closes else "l"], p, -1, 25)
    return (1 if up else 0, -1 if down else 0)


def path(bars, venue, t, minutes=None, closes=False):
    """PD-07 per-window label from close at open-index t; horizon is next 12 bars."""
    minutes = minutes or {}
    result = dict(t=t, first_bar_ms=None, lower_ms=None, upper_ms=None,
                  first_side=None, expansion_side=0, expansion_close_ms=None,
                  resolution=None, refinement="not_applicable", valid=False,
                  coarse_first_side=None, coarse_lower_ms=None, coarse_upper_ms=None)
    seq = [bars.get(t+j*F) for j in range(13)]
    if not all(valid_bar(x) for x in seq):
        return result
    result["valid"] = True
    p = seq[0]["c"]
    for j, b in enumerate(seq[1:], 1):
        at = t + j*F
        if not result["expansion_side"]:
            for s in (1, -1):
                if ge(b["c"], p, s, 50):
                    result.update(expansion_side=s, expansion_close_ms=at+F)
                    break
        if result["first_bar_ms"] is not None:
            continue
        up, down = touched(b, p, closes)
        if not (up or down):
            continue
        result.update(first_bar_ms=at, lower_ms=at+F if closes else at,
                      upper_ms=at+F, first_side=up+down,
                      resolution="close" if closes else "5m", coarse_first_side=up+down,
                      coarse_lower_ms=at+F if closes else at, coarse_upper_ms=at+F)
        if not closes:
            small, quality = refine(venue, at, b, minutes)
            result["refinement"] = quality
            if small is not None:
                for k, m in enumerate(small):
                    u, d = touched(m, p)
                    if u or d:
                        result.update(lower_ms=at+k*MINUTE, upper_ms=at+(k+1)*MINUTE,
                                      first_side=u+d, resolution="1m")
                        break
    return result


def classify(p, received_ms, policy):
    """Conservative label; equality at either lead boundary is treated explicitly."""
    if received_ms is None:
        return "unavailable"
    if received_ms-(p["t"]+F) >= policy.expiry_ms:
        return "expired"
    if not p["valid"]:
        return "missing"
    if p["first_bar_ms"] is None:
        return "quiet"
    if p["first_side"] == 0:
        return "both"
    if not p["expansion_side"]:
        return "small"
    if p["first_side"] != p["expansion_side"]:
        return "reversal"
    if p["lower_ms"]-received_ms >= policy.min_lead_ms:
        return "early"
    if p["upper_ms"]-received_ms < policy.min_lead_ms:
        return "fast"
    return "uncertain"


def event_pool(bars, venue, start, end, minutes):
    """Same 1% close shock universe as Lab/OC-01; missing endpoints are not negatives."""
    shock = {}
    for t in sorted(bars):
        if all(valid_bar(bars.get(t-j*F)) for j in range(13)):
            c, anchor = bars[t]["c"], bars[t-12*F]["c"]
            shock[t] = next((s for s in (1, -1) if ge(c, anchor, s, 100)), 0)
    events, unknown = [], []
    for e in range(start+12*F, end, F):
        if any(e-j*F not in shock for j in range(13)):
            unknown.append(e)
            continue
        s = shock[e]
        if not s or any(shock[e-j*F] == s for j in range(1, 13)):
            continue
        p = path(bars, venue, e-12*F, minutes)
        events.append(dict(t=e, side=s, path=p))
    return events, unknown


def room(bars, e, t, side):
    if not all(valid_bar(bars.get(i)) for i in (e, t, t+2*F)):
        return False
    return (ge(bars[e]["c"], bars[t]["c"], side, 75)
            and ge(bars[e]["c"], bars[t+2*F]["o"], side, 50))


def edge(event, bar_t, received_ms, bars, policy):
    """Known-side event path, but no model direction; possible isn't a definite hit."""
    end, side, p = event["t"], event["side"], event["path"]
    if not end-12*F <= bar_t <= end-2*F or received_ms is None:
        return None
    if received_ms-(bar_t+F) >= policy.expiry_ms or not room(bars, end, bar_t, side):
        return None
    # v1 is deliberately stricter than OC-01 close onset: PD-07's first ANY side
    # and first 50bp close must agree with this 1% event's direction.
    if (not p["valid"] or p["first_bar_ms"] is None
            or p["expansion_side"] != side or p["first_side"] not in (0, side)):
        return None
    lower, upper = p["lower_ms"]-received_ms, p["upper_ms"]-received_ms
    if upper < policy.min_lead_ms:
        return None
    return "confirmed" if p["first_side"] == side and lower >= policy.min_lead_ms else "possible"


def greedy(graph):
    used, matches = set(), {}
    for e in sorted(graph):
        for t in sorted(graph[e]):
            if t not in used:
                matches[e] = t
                used.add(t)
                break
    return matches


def maximum_count(graph):
    """Deterministic augmenting paths, iterative (no recursion limit on long cohorts)."""
    owners, paired = {}, {}
    for root in sorted(graph):
        todo, parents, seen = deque([root]), {}, {root}
        free = None
        while todo and free is None:
            e = todo.popleft()
            for t in sorted(graph[e]):
                if t in parents:
                    continue
                parents[t] = e
                if t not in owners:
                    free = t
                    break
                prior = owners[t]
                if prior not in seen:
                    seen.add(prior)
                    todo.append(prior)
        if free is None:
            continue
        t = free
        while t is not None:
            e = parents[t]
            prev = paired.get(e)
            paired[e], owners[t] = t, e
            t = prev
    return len(paired)


def receipt(row, policy, bar):
    if row["status"] != "ready" or not valid_bar(bar):
        return None
    close = row["t"]+F
    at = (close+policy.delay_ms if policy.receipt_mode == "simulated"
          else row.get("received_ms"))
    # Historical replay can use T+60s features. It cannot claim a T+15s receipt.
    if (type(at) is not int or at < close or row["asof_ms"] > at
            or row.get("recorded_ms", close) > at or bar.get("available_ms", close) > row["asof_ms"]):
        return None
    return at


def schedule(grid, decisions, bars, policy):
    counts, last, ledger = Counter(), None, []
    for t in grid:
        row = decisions.get(t)
        if row is None:
            ledger.append(dict(t=t, state="missing_decision"))
            continue
        at = receipt(row, policy, bars.get(t))
        item = dict(t=t, state="silent", received_ms=at, directions=row["directions"],
                    requested=row["alert"])
        if row["status"] != "ready":
            item["state"] = "missing_decision"
        elif row["alert"]:
            block = t // policy.block_ms
            if last is not None and t-last <= policy.cooldown_bars*F:
                item["state"] = "cooldown"
            elif counts[block] >= policy.per_block:
                item["state"] = "budget"
            else:
                # Consume on request, not only if outcome is priceable or prompt.
                last = t
                counts[block] += 1
                item["state"] = "accepted"
        ledger.append(item)
    return ledger


def direction_stats(alerts, heads, target):
    """Abstention is not correct; unknown outcomes never turn into wrong direction."""
    result = {}
    for name in heads:
        known = [r for r in alerts if r[target] in (-1, 0, 1)]
        sides = Counter(r["directions"][name] for r in alerts)
        right = sum(r[target] != 0 and r["directions"][name] == r[target] for r in known)
        abstain = sum(r["directions"][name] == 0 for r in known)
        result[name] = dict(total=len(alerts), known=len(known), unknown=len(alerts)-len(known),
                            right=right, wrong=len(known)-right-abstain, abstain=abstain,
                            accuracy=rate(right, len(known)), long=sides[1], short=sides[-1],
                            flat=sides[0], by_target={
                                label: dict(n=sum(r[target]==s for r in known),
                                            right=sum(r[target]==s and r["directions"][name]==s for r in known),
                                            wrong=sum(r[target]==s and r["directions"][name]==-s for r in known),
                                            abstain=sum(r[target]==s and r["directions"][name]==0 for r in known))
                                for s, label in ((1, "up"), (-1, "down"))})
    return result


def evaluate_venue(bars, decisions, venue, start, end, policy, minutes, heads):
    grid = range(start, end-12*F, F)
    ledger = schedule(grid, decisions, bars, policy)
    alerts = [r for r in ledger if r["state"] == "accepted"]
    accepted = {r["t"]: r for r in alerts}
    events, unknown = event_pool(bars, venue, start, end, minutes)
    guaranteed, possible = {}, {}
    slots = {r["t"]: r["received_ms"] for r in ledger if r.get("received_ms") is not None}
    for ev in events:
        e = ev["t"]
        g, p, feasible = [], [], []
        for t in range(e-12*F, e-F, F):
            if t not in slots:
                continue
            state = edge(ev, t, slots[t], bars, policy)
            if state == "confirmed":
                feasible.append(t)
                if t in accepted:
                    g.append(t)
            if state and t in accepted:
                p.append(t)
        guaranteed[e], possible[e] = g, p
        ev.update(confirmed_slots=feasible, confirmed_alerts=g, possible_alerts=p)
    matches = greedy(guaranteed)
    events_by_t = {ev["t"]: ev for ev in events}
    reverse = {t: e for e, t in matches.items()}
    leads, lead_uppers = [], []
    possible_set = {t for ts in possible.values() for t in ts}
    confirmed_set = {t for ts in guaranteed.values() for t in ts}
    unknown_set = set(unknown)
    for ev in events:
        ev["matched_t"] = matches.get(ev["t"])
    for a in alerts:
        t, at = a["t"], a["received_ms"]
        p = path(bars, venue, t, minutes)
        state = classify(p, at, policy)
        coarse = dict(p, first_side=p["coarse_first_side"], lower_ms=p["coarse_lower_ms"],
                      upper_ms=p["coarse_upper_ms"])
        a.update(path=p, window_state=state, coarse_window_state=classify(coarse,at,policy),
                 window_target=p["first_side"] if state=="early" else None,
                 matched_event=reverse.get(t), event_target=None,
                 event_lead_ms=None, delayed_target=None, abs50=None,
                 possible_event=t in possible_set)
        if at is not None:
            a["window_lead_ms"] = ([p["lower_ms"]-at, p["upper_ms"]-at]
                                   if p["lower_ms"] is not None else None)
        if t in reverse:
            ev = events_by_t[reverse[t]]
            ep = ev["path"]
            a["event_target"] = ev["side"]
            a["event_lead_ms"] = [ep["lower_ms"]-at, ep["upper_ms"]-at]
            leads.append(a["event_lead_ms"][0])
            lead_uppers.append(a["event_lead_ms"][1])
        # Unmatched is not synonymous with a known false alarm. Label what is known.
        if t in reverse:
            reason = "matched"
        elif at is None:
            reason = "unavailable"
        elif state == "expired":
            reason = "expired"
        elif any(e in unknown_set for e in range(t+2*F, t+13*F, F)):
            reason = "unknown_market"
        elif t in confirmed_set:
            reason = "confirmed_conflict"
        elif t in possible_set:
            reason = "possible_path"
        else:
            reason = "no_qualifying_event"
        a["event_state"] = reason
        # Direction-only terminal diagnostic on all priceable accepted alerts.
        if p["valid"] and at is not None and at < t+F+policy.expiry_ms:
            change = bars[t+12*F]["c"]/bars[t+2*F]["o"]-1
            a.update(delayed_target=(1 if change > 0 else -1 if change < 0 else 0),
                     abs50=abs(change)>=.005-EPS)
    n, h, e = len(alerts), len(matches), len(events)
    states = Counter(r["window_state"] for r in alerts)
    coarse_states = Counter(r["coarse_window_state"] for r in alerts)
    status = Counter(r["state"] for r in ledger)
    unresolved = sum(r["window_state"] in ("missing", "both", "uncertain", "unavailable") for r in alerts)
    priced = [a for a in alerts if a["abs50"] is not None]
    reasons = Counter(a["event_state"] for a in alerts)
    timing = dict(alerts=n, events=e, hits=h, missed=e-h, unmatched=n-h,
                  precision=rate(h, n), recall=rate(h, e), f1=rate(2*h, n+e),
                  unmatched_rate=rate(n-h, n), feasible_events=sum(bool(x["confirmed_slots"]) for x in events),
                  missed_feasible=sum(x["matched_t"] is None and bool(x["confirmed_slots"]) for x in events),
                  missed_no_confirmed_slot=sum(x["matched_t"] is None and not x["confirmed_slots"] for x in events),
                  alert_states=dict(sorted(reasons.items())),
                  known_no_qualifying_event=reasons["no_qualifying_event"],
                  known_no_qualifying_event_rate=rate(reasons["no_qualifying_event"], n),
                  confirmed_maximum=maximum_count(guaranteed),
                  possible_ceiling=maximum_count(possible),
                  possible_unmatched=len(possible_set-set(reverse)),
                  lead_lower_median_ms=median(leads) if leads else None,
                  lead_upper_median_ms=median(lead_uppers) if lead_uppers else None,
                  by_event_side={label: dict(events=sum(x["side"]==s for x in events),
                                            hits=sum(x["side"]==s and x["matched_t"] is not None for x in events))
                                 for s, label in ((1, "up"), (-1, "down"))})
    daily = defaultdict(lambda: dict(alerts=0, events=0, hits=0, requested=0))
    for d in range(start//DAY, (end-1)//DAY+1):
        daily[d]
    for a in ledger:
        daily[a["t"]//DAY]["requested"] += int(a.get("requested", False))
        daily[a["t"]//DAY]["alerts"] += int(a["state"]=="accepted")
    for ev in events:
        daily[ev["t"]//DAY]["events"] += 1
        daily[ev["t"]//DAY]["hits"] += int(ev["matched_t"] is not None)
    block_usage = Counter(a["t"]//policy.block_ms for a in alerts)
    blocks = [dict(start_ms=k*policy.block_ms, alerts=block_usage[k])
              for k in range(start//policy.block_ms, (end-12*F-1)//policy.block_ms+1)]
    quality = dict(planned=len(grid), ready=len(grid)-status["missing_decision"],
                   receivable=sum(r.get("received_ms") is not None for r in ledger),
                   unknown_event_ends=len(unknown),
                   bar_gaps=sum(not valid_bar(bars.get(t)) for t in range(start, end, F)),
                   unknown_windows=states["missing"]+states["unavailable"],
                   expired=states["expired"],
                   timely_receivable_alerts=sum(a["received_ms"] is not None
                       and a["received_ms"]<a["t"]+F+policy.expiry_ms for a in alerts),
                   unresolved_windows=unresolved, requested=sum(bool(r.get("requested")) for r in ledger),
                   suppressed_budget=status["budget"], suppressed_cooldown=status["cooldown"])
    return dict(timing=timing, window=dict(counts=dict(sorted(states.items())),
                coarse_counts=dict(sorted(coarse_states.items())),
                early_rate=rate(states["early"], n), unresolved=unresolved,
                abs50=rate(sum(a["abs50"] for a in priced), len(priced)), priceable=len(priced)),
                direction=dict(matched_event=direction_stats([a for a in alerts if a["matched_event"] is not None], heads, "event_target"),
                               early_window=direction_stats([a for a in alerts if a["window_state"]=="early"], heads, "window_target"),
                               delayed_all=direction_stats(alerts, heads, "delayed_target")),
                quality=quality, days=[dict(day=d, **daily[d]) for d in sorted(daily)], blocks=blocks,
                decisions=ledger, events=events, unknown_event_endpoints=unknown)
