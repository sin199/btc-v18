"""Independent replay of a V21 exit path with unsigned prices and explicit sides."""


def _fee_floor(x, side):
    # Net cash in units of 1e-8 ticks after adverse fills and two taker fees.
    opened = x*(10000+side*2)

    def cash(y):
        closed = y*(10000-side*2)
        return side*10000*(closed-opened)-5*(opened+closed)

    step = cash(x+side)-cash(x)
    distance = (-cash(x)+step-1)//step
    price = x+side*distance
    if not cash(price-side)<0<=cash(price):
        raise AssertionError("wrong break-even tick")
    return price


def check_path(bars, i, start, side, regime, tick, actual):
    """Validate all executable legs, their order, prices, flags and stop changes."""
    end = i+48
    if (tick not in (.01, .1) or side not in (-1,1)
            or regime not in ("trend", "range", "expansion")
            or i<14 or not i+2<=start<=i+15 or end>=len(bars)):
        raise ValueError("invalid trade")
    scale = 10 if tick==.1 else 100
    o,h,l,c,v = (bars[key].to_numpy(copy=False) for key in "ohlcv")
    if not v[start]>0:
        raise ValueError("untradable_entry")

    # The ATR includes the signal but excludes every confirmation bar.
    total = 0.
    for k in range(i-13,i+1):
        high,low,old = float(h[k]),float(l[k]),float(c[k-1])
        total += max(high-low,abs(high-old),abs(low-old))
    span = round(total*scale)
    ref = round(float(c[i])*scale)
    risk = max(-(-span//7),-(-3*ref//1000))
    x = round(float(o[start])*scale)
    be = _fee_floor(x,side)
    long = side==1
    initial = x-risk if long else x+risk
    target = x+risk if long else x-risk
    stop = initial
    exits, updates = [], []
    ambiguous = False
    peak = x
    for j in range(start,end+1):
        if not v[j]>0:
            continue
        opened,high,low = (round(float(a[j])*scale) for a in (o,h,l))
        if long:
            gap,limit = opened<=stop,opened>=target
            touched,profit = low<=stop,high>=target
        else:
            gap,limit = opened>=stop,opened<=target
            touched,profit = high>=stop,low<=target

        # An opening target has priority over later stops in that same bar.
        # If both are intrabar, the whole position exits at the stop.
        if not exits and not gap:
            if limit or (profit and not touched):
                exits.append(dict(j=j,price=target/scale,weight=.5,reason="target",
                                  at="open" if limit else "intrabar"))
            elif touched and profit:
                ambiguous = True
        remaining = .5 if exits else 1.
        if gap or touched:
            why = "initial" if stop==initial else "breakeven" if stop==be else "trail"
            exits.append(dict(j=j,price=(opened if gap else stop)/scale,weight=remaining,
                              reason=why,at="open" if gap else "intrabar"))
            break
        close = round(float(c[j])*scale)
        if j==end:
            exits.append(dict(j=j,price=close/scale,weight=remaining,reason="expiry",at="close"))
            break
        peak = max(peak,close) if long else min(peak,close)
        if exits:
            candidate = max(peak-risk,be) if long else min(peak+risk,be)
            if candidate!=stop:  # running peak and fixed R imply monotonicity
                stop = candidate
                updates.append(dict(j=j+1,stop=stop/scale))
    else:
        raise ValueError("untradable_expiry")
    expected = dict(initial=initial/scale,target=target/scale,be=be/scale,distance=risk/scale,
                    legs=exits,moves=updates,ambiguous=ambiguous)
    if actual!=expected:
        raise AssertionError((i,start,side,regime,tick,expected,actual))
