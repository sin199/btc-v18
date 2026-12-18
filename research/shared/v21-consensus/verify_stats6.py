"""Independent audit of the three registered consensus intervals, using day sums."""
import numpy as np

DAY = 86_400_000
FIRST, END = 1640995200000, 1797379200000
BLOCK = 28


def _daily(book):
    # Both observation slots enter a single row, including days with no trades.
    main = book[(book.period=="main") & (book.venue=="bn") & (book.window=="open")]
    days = np.arange(FIRST, END, DAY)
    expected = days[:, None] + np.array([DAY//3, 2*DAY//3])
    np.testing.assert_array_equal(np.sort(main.t.to_numpy()), expected.ravel())
    totals = np.zeros((len(days), 2, 3))
    for row in main.itertuples():
        if row.status!="fill" or row.group not in ("agree","split") or not np.isfinite(row.funded):
            continue
        slot = (row.t-FIRST)//DAY
        group = 0 if row.group=="agree" else 1
        totals[slot,group] += (1, row.funded, int(row.funded<=-100))
    return totals


def _metrics(totals):
    count, cash, losses = totals.transpose(2, 1, 0)

    def rates(amount):
        return np.divide(amount, count, out=np.full_like(count, np.nan), where=count>0)

    agree, split = rates(cash)
    a_loss, s_loss = rates(losses)
    return {"agree_bp": agree, "gap_bp": agree-split, "loss_gap": s_loss-a_loss}


def check(book, intervals):
    """Check estimates, valid replicate counts and percentile bounds without refitting."""
    if not __debug__:
        raise RuntimeError("Enable assertions for statistical verification")
    daily = _daily(book)
    n = len(daily)
    starts = np.random.default_rng(2106).integers(n, size=(10000,(n+BLOCK-1)//BLOCK))
    widths = np.minimum(BLOCK, n-np.arange(0,n,BLOCK))
    # Extend by 27 days to support a full block starting on the last calendar day.
    prefix = np.concatenate([np.zeros_like(daily[:1]),daily,daily[:BLOCK-1]]).cumsum(axis=0)
    draws = np.zeros((len(starts),2,3))
    for offsets, width in zip(starts.T, widths):
        draws += prefix[offsets+width] - prefix[offsets]

    actual = _metrics(daily.sum(axis=0,keepdims=True))
    reported = intervals.set_index("metric",verify_integrity=True)
    assert set(reported.index)==set(actual)
    for key, sample in _metrics(draws).items():
        valid = sample[np.isfinite(sample)]
        row = reported.loc[key]
        assert row.valid == len(valid), key
        bounds = np.quantile(valid,[1/120,119/120]) if len(valid) else [np.nan,np.nan]
        np.testing.assert_allclose([row.estimate,row.lo,row.hi], [actual[key][0],*bounds],
                                   rtol=0,atol=1e-8,err_msg=key)
