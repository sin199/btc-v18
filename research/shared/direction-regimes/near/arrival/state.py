"""Pure offline classification of closed bars. No market, trading or account client."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Candle:
    start_ms:int
    end_ms:int
    opening:int
    high:int
    low:int
    close:int
    volume:int


@dataclass(frozen=True)
class Status:
    kind:str
    observed_until:int
    first_minute:int
    last_price:int
    warning_side:int


def classify(t,arrival_ms,reserve_seconds,prior_close,observations):
    """T is the UTC anchor, prices are integer USDT cents, and end_ms is exclusive.

    The input consists solely of available minute bars beginning at T. Ignore
    any later observations even if the caller accidentally includes them.
    The returned warning_side is the location of the close, never a forecast.
    """
    if reserve_seconds<0 or t%60000 or arrival_ms<t:
        raise ValueError('invalid clock')
    cutoff=arrival_ms-1000*reserve_seconds
    count=(cutoff-t)//60000
    unknown=Status('unknown',t,-1,0,0)
    if prior_close<=0 or count<1:
        return unknown
    first=-1
    bars=iter(observations)
    for i in range(count):
        row=next(bars,None)
        if row is None:
            return unknown
        expected=t+i*60000
        if (row.start_ms!=expected or row.end_ms!=expected+60000 or row.end_ms>cutoff or
            row.volume<=0 or row.low<=0 or not row.low<=row.opening<=row.high or
            not row.low<=row.close<=row.high):
            return unknown
        if first<0 and max(row.high-prior_close,prior_close-row.low)*500>=prior_close:
            first=i
    if first>=0:
        return Status('moved',row.end_ms,first,row.close,0)
    delta=row.close-prior_close
    if abs(delta)*10000>=15*prior_close:
        return Status('near',row.end_ms,-1,row.close,1 if delta>0 else -1)
    return Status('inside',row.end_ms,-1,row.close,0)
