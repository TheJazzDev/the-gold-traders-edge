"""
Market data as arrays, plus unit, trend, EMAs, bands and swings.

Rule for every array here: the value at M1 candle i is what was known when
candle i opened, so it is built only from candles that had closed by then.
"""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

UNIT_BARS = 288      # M5 candles in the average range
TREND_MINUTES, TREND_EMA, TREND_SLOPE = 15, 50, 4
SWING_SIDE = 5


def ema(values: np.ndarray, span: int) -> np.ndarray:
    return pd.Series(values).ewm(span=span, adjust=False, min_periods=span).mean().to_numpy()


@dataclass
class Market:
    time: np.ndarray  # minutes since 1970, UTC
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    spread: np.ndarray
    index: pd.DatetimeIndex
    unit: np.ndarray = field(default=None)
    trend: np.ndarray = field(default=None)

    @classmethod
    def from_frame(cls, df: pd.DataFrame, allow_short: bool = False) -> 'Market':
        """`allow_short` skips the check that there is enough history for the unit and trend."""
        time = df.index.to_numpy().astype('datetime64[m]').astype(np.int64)
        arrays = [df[c].to_numpy(float) for c in ('open', 'high', 'low', 'close', 'spread')]
        market = cls(time, *arrays, index=df.index)
        market.unit, market.trend = _unit(market), _trend(market)
        if not allow_short and not np.isfinite(market.unit).any():
            raise ValueError('not enough history for the average range')
        return market

    def __len__(self):
        return len(self.time)


@dataclass
class Bars:
    """Larger candles built from M1. `end` is the minute each one closes."""
    end: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray

    @classmethod
    def build(cls, market: Market, minutes: int) -> 'Bars':
        bucket = market.time // minutes
        first = np.flatnonzero(np.r_[True, bucket[1:] != bucket[:-1]])
        last = np.r_[first[1:], len(bucket)] - 1
        return cls((bucket[first] + 1) * minutes, market.open[first], np.maximum.reduceat(market.high, first),
                   np.minimum.reduceat(market.low, first), market.close[last])

    def as_of(self, values: np.ndarray, time: np.ndarray) -> np.ndarray:
        """`values` (one per bar) as known at each M1 open: the last closed bar's."""
        at = np.searchsorted(self.end, time, side='right') - 1
        return np.where(at >= 0, np.asarray(values, float)[np.maximum(at, 0)], np.nan)


def _unit(market: Market) -> np.ndarray:
    bars = Bars.build(market, 5)
    average = pd.Series(bars.high - bars.low).rolling(UNIT_BARS).mean().to_numpy()
    return bars.as_of(average, market.time)


def _trend(market: Market) -> np.ndarray:
    bars = Bars.build(market, TREND_MINUTES)
    line = ema(bars.close, TREND_EMA)
    before = np.r_[np.full(TREND_SLOPE, np.nan), line[:-TREND_SLOPE]][:len(line)]
    up = (bars.close > line) & (line > before)
    down = (bars.close < line) & (line < before)
    return np.nan_to_num(bars.as_of(up.astype(float) - down.astype(float), market.time)).astype(int)


def swing_points(high: np.ndarray, side: int = SWING_SIDE):
    """Positions of swing highs and the bar at whose close each is known.
    For swing lows pass the negated lows."""
    width = 2 * side + 1
    if len(high) < width:
        return np.array([], int), np.array([], int)
    windows = np.lib.stride_tricks.sliding_window_view(high, width)
    others = np.delete(windows, side, axis=1).max(axis=1)
    positions = np.flatnonzero(windows[:, side] > others) + side
    return positions, positions + side


def fib_level(low, high, ratio: float, side: int):
    """Pullback level of a low-to-high leg: below the high for buys (+1),
    above the low for sells (-1)."""
    return high - ratio * (high - low) if side == 1 else low + ratio * (high - low)
