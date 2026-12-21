"""Direction-neutral opportunity scores for closed five-minute candles."""

import numpy as np
import pandas as pd


def screen(bars: pd.DataFrame) -> pd.DataFrame:
    """Rank one-hour movement opportunity using data available at each close.

    ``bars`` contains ordered, continuous UTC five-minute candles. Its open,
    high, low, close and volume columns use one venue's units. Optional taker
    buy volume is unnecessary for this direction-neutral score.

    ``room_bp`` is a one-hour volatility proxy in basis points. It combines
    12- and 72-bar RMS log returns with a 12-bar high-low volatility estimate.
    ``score`` adds a bounded adjustment for relative 15-minute volume.
    ``basic_score`` is the one-hour scale of the 12-bar RMS alone. All three
    use the same eligible rows. Neither score estimates a probability or a
    tradable return. Selection thresholds and frequency controls are external.
    """
    prices = bars[['open', 'high', 'low', 'close', 'volume']].astype(float)
    valid_bar = (
        np.isfinite(prices).all(axis=1)
        & (prices['low'] > 0)
        & (prices['low'] <= prices[['open', 'close']].min(axis=1))
        & (prices['high'] >= prices[['open', 'close']].max(axis=1))
        & (prices['volume'] >= 0)
    )
    prices = prices.where(valid_bar, axis=0)

    hour = 12
    scale_bp = 10_000 * np.sqrt(hour)
    squared_return = np.log(prices['close']).diff().pow(2)
    fast_rms = np.sqrt(squared_return.rolling(hour).mean())
    slow_rms = np.sqrt(squared_return.rolling(6 * hour).mean())
    log_range = np.log(prices['high']) - np.log(prices['low'])
    range_rms = np.sqrt(log_range.pow(2).rolling(hour).mean() / (4 * np.log(2)))
    room = scale_bp * (0.50 * fast_rms + 0.25 * slow_rms + 0.25 * range_rms)

    recent_volume = prices['volume'].rolling(3).sum()
    # End the comparison before the three candles in the numerator.
    reference_volume = recent_volume.shift(3).rolling(24 * hour).median()
    volume_ratio = recent_volume / reference_volume.where(reference_volume > 0)
    volume_factor = 1 + 0.20 * np.log(volume_ratio.clip(lower=0.5, upper=2.0))
    eligible = np.isfinite(room) & np.isfinite(volume_ratio)

    return pd.DataFrame({
        'score': (room * volume_factor).where(eligible),
        'room_bp': room.where(eligible),
        'eligible': eligible,
        'basic_score': (scale_bp * fast_rms).where(eligible),
        'volume_ratio': volume_ratio,
    }, index=bars.index)
