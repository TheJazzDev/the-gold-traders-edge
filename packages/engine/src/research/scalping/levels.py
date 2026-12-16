"""The 22 candidates, fixed before any result (design doc, 2026-12-16)."""
from dataclasses import dataclass
from typing import Dict

import numpy as np
import pandas as pd

from .clock import NEW_YORK, utc_to_zone
from .indicators import Bars, Market, ema, fib_level, swing_points

FIBS = (0.382, 0.5, 0.618)
EMAS = (20, 50)
BAND_LENGTH, BAND_WIDTH = 20, 2.0
ROUND_STEPS = (10, 50)
OPENS = {'london open': ('Europe/London', 8 * 60), 'new york open': (NEW_YORK, 8 * 60 + 30)}
OPEN_MINUTES = 30
NOT_A_FAKE = 0.3  # units: a shifted round number this close to a real one is dropped
DAY_STARTS = pd.Timedelta(hours=6)  # 18:00 New York is hour 0 of the next trading day


@dataclass
class Candidate:
    name: str
    kind: str          # 'level', 'sweep' or 'open'
    level: np.ndarray  # price known at each candle's open; for 'open', 1.0 inside the window
    minutes: int = 1   # candle size the level comes from


def _side(market: Market, for_buys: np.ndarray, for_sells: np.ndarray) -> np.ndarray:
    return np.where(market.trend == 1, for_buys, np.where(market.trend == -1, for_sells, np.nan))


def _nearest(market: Market, upper: np.ndarray, lower: np.ndarray) -> np.ndarray:
    """Of two prices, the closer one on the pullback side of the last close."""
    last = np.r_[np.nan, market.close[:-1]]
    below = np.where(upper < last, upper, np.where(lower < last, lower, np.nan))
    above = np.where(lower > last, lower, np.where(upper > last, upper, np.nan))
    return _side(market, below, above)


def _carry(size: int, at: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Step series holding each value from bar `at` onward."""
    if len(at) == 0:
        return np.full(size, np.nan)
    found = np.searchsorted(at, np.arange(size), side='right') - 1
    return np.where(found >= 0, values[np.maximum(found, 0)], np.nan)


def _legs(bars: Bars):
    """Per bar: the last swing high with the swing low before it, and the
    last swing low with the swing high before it."""
    size = len(bars.end)
    hi, hi_known = swing_points(bars.high)
    lo, lo_known = swing_points(-bars.low)

    def before(position, others, prices):
        found = np.searchsorted(others, position, side='left') - 1
        return np.where(found >= 0, prices[others][np.maximum(found, 0)] if len(others) else np.nan, np.nan)

    up = _carry(size, hi_known, before(hi, lo, bars.low)), _carry(size, hi_known, bars.high[hi])
    down = _carry(size, lo_known, bars.low[lo]), _carry(size, lo_known, before(lo, hi, bars.high))
    return up, down


def _candle_levels(market: Market, minutes: int, shift) -> Dict[str, Candidate]:
    bars, tag = Bars.build(market, minutes), f'M{minutes}'

    def seen(values):
        return bars.as_of(values, market.time)

    out = {}
    (up_low, up_high), (down_low, down_high) = _legs(bars)
    up_low, up_high, down_low, down_high = map(seen, (up_low, up_high, down_low, down_high))
    for ratio in FIBS:
        buys = np.where(up_high - up_low >= market.unit, fib_level(up_low, up_high, ratio, 1), np.nan)
        sells = np.where(down_high - down_low >= market.unit, fib_level(down_low, down_high, ratio, -1), np.nan)
        out[f'fib {ratio * 100:.1f} {tag}'] = _side(market, buys + shift, sells + shift)
    for span in EMAS:
        line = seen(ema(bars.close, span)) + shift
        out[f'EMA{span} {tag}'] = _side(market, line, line)
    closes = pd.Series(bars.close).rolling(BAND_LENGTH)
    middle, width = closes.mean().to_numpy(), BAND_WIDTH * closes.std(ddof=0).to_numpy()
    out[f'Bollinger {tag}'] = _side(market, seen(middle - width) + shift, seen(middle + width) + shift)
    found = {name: Candidate(name, 'level', level, minutes) for name, level in out.items()}
    name = f'stop hunt {tag}'
    found[name] = Candidate(name, 'sweep', _side(market, down_low + shift, up_high + shift), minutes)
    return found


def day_range_levels(market: Market):
    """Previous trading day's high and low."""
    day = (utc_to_zone(market.index, NEW_YORK) + DAY_STARTS).normalize()
    codes, days = pd.factorize(day)
    high = pd.Series(market.high).groupby(codes).max().to_numpy()
    low = pd.Series(market.low).groupby(codes).min().to_numpy()
    return np.r_[np.nan, high][codes], np.r_[np.nan, low][codes]


def _day_open(market: Market) -> np.ndarray:
    day = (utc_to_zone(market.index, NEW_YORK) + DAY_STARTS).normalize()
    first = np.r_[True, day[1:] != day[:-1]]
    opened = market.open[np.maximum.accumulate(np.where(first, np.arange(len(market)), 0))]
    return np.where(first, np.nan, opened)


def _session(market: Market, start: int, end: int):
    """High and low of start:00-end:00 UTC, known from end:00 to midnight."""
    hour, day = market.time // 60 % 24, market.time // 1440
    inside = (hour >= start) & (hour < end)
    codes, _ = pd.factorize(day)
    high = pd.Series(np.where(inside, market.high, np.nan)).groupby(codes).max().to_numpy()[codes]
    low = pd.Series(np.where(inside, market.low, np.nan)).groupby(codes).min().to_numpy()[codes]
    return np.where(hour >= end, high, np.nan), np.where(hour >= end, low, np.nan)


def _known_prices(market: Market, shift) -> Dict[str, Candidate]:
    last = np.r_[np.nan, market.close[:-1]]
    day_open = _day_open(market) + shift

    def nearest(high, low):
        return _nearest(market, high + shift, low + shift)

    out = {
        'previous day high/low': nearest(*day_range_levels(market)),
        'Asian high/low': nearest(*_session(market, 0, 7)),
        'London high/low': nearest(*_session(market, 7, 12)),
        'day open': _side(market, day_open, day_open),
    }
    for step in ROUND_STEPS:
        below = (np.ceil((last - shift) / step) - 1) * step + shift
        above = (np.floor((last - shift) / step) + 1) * step + shift
        off = np.abs(shift - np.round(shift / step) * step)
        too_close = (np.abs(shift) > 0) & (off < NOT_A_FAKE * market.unit)
        out[f'${step} steps'] = np.where(too_close, np.nan, _side(market, below, above))
    return {name: Candidate(name, 'level', level) for name, level in out.items()}


def _open_windows(market: Market) -> Dict[str, Candidate]:
    out = {}
    for name, (zone, start) in OPENS.items():
        local = utc_to_zone(market.index, zone)
        minute = local.hour * 60 + local.minute
        inside = (minute >= start) & (minute < start + OPEN_MINUTES)
        out[name] = Candidate(name, 'open', np.where(inside, 1.0, np.nan))
    return out


def build_levels(market: Market, shift=0.0) -> Dict[str, Candidate]:
    """All 22. A non-zero `shift` (dollars, per candle) gives fake versions of
    the price levels; it goes in before the nearest level is picked, so fakes
    are as reachable as the real ones. The opens have no fake version."""
    return {**_candle_levels(market, 1, shift), **_candle_levels(market, 5, shift),
            **_known_prices(market, shift), **_open_windows(market)}
