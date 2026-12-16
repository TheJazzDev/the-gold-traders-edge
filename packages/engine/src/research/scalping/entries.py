"""From a level to entries: touch, then a candle that closes back in the
trend's direction, then in at the next open."""
import numpy as np

from .indicators import Market
from .levels import Candidate

TOUCH, AWAY = 0.1, 1.0        # units
ENTRY_MINUTES = 5             # from the touch to the confirming candle
SWEEP_CANDLES = 3             # a stop hunt closes back inside within this many


def _mirrored(market: Market, side: int):
    """Prices with sells turned upside down, so one rule serves both sides."""
    if side == 1:
        return market.open, market.high, market.low, market.close
    return -market.open, -market.low, -market.high, -market.close


def _confirmed(market, side, start, limit, opened, close, above) -> int:
    """Entry position after the first confirming candle, or -1."""
    size = len(market)
    k = start
    while k + 1 < size and market.time[k] - market.time[start] < limit:
        if market.trend[k] != side:
            return -1
        if close[k] > opened[k] and close[k] > above:
            in_time = market.time[k + 1] - market.time[k] <= ENTRY_MINUTES
            return k + 1 if in_time and market.trend[k + 1] == side else -1
        k += 1
    return -1


def _level_entries(market: Market, candidate: Candidate, side: int) -> list:
    opened, _, low, close = _mirrored(market, side)
    level = candidate.level * side
    last_close = np.r_[np.nan, close[:-1]]
    sweep = candidate.kind == 'sweep'
    with np.errstate(invalid='ignore'):
        reached = low < level if sweep else low <= level + TOUCH * market.unit
        touches = np.flatnonzero((market.trend == side) & np.isfinite(market.unit) & (last_close > level) & reached)
        away = np.cumsum(np.abs(close - level) >= AWAY * market.unit)
    limit = SWEEP_CANDLES * candidate.minutes if sweep else ENTRY_MINUTES
    entries, last = [], None
    for i in touches:
        same_level = last is not None and abs(level[i] - level[last]) < AWAY * market.unit[i]
        if same_level and away[i - 1] <= away[last]:
            continue  # still the same visit
        last = i
        entry = _confirmed(market, side, i, limit, opened, close, level[i])
        if entry >= 0:
            entries.append(entry)
    return entries


def breakouts(market: Market) -> np.ndarray:
    """Entry positions after any candle that closes beyond the one before it,
    with the trend. The session opens and their random controls use this."""
    k = np.arange(1, len(market) - 1)
    side = market.trend[k]
    beyond = np.where(side == 1, market.close[k] > market.high[k - 1],
                      np.where(side == -1, market.close[k] < market.low[k - 1], False))
    ready = np.isfinite(market.unit[k + 1]) & (market.trend[k + 1] == side)
    in_time = market.time[k + 1] - market.time[k] <= ENTRY_MINUTES
    return k[beyond & ready & in_time] + 1


def _open_entries(market: Market, candidate: Candidate) -> np.ndarray:
    entries = breakouts(market)
    entries = entries[np.isfinite(candidate.level[entries - 1])]
    _, first = np.unique(market.time[entries] // 1440, return_index=True)
    return entries[first]


def find_entries(market: Market, candidate: Candidate) -> np.ndarray:
    if candidate.kind == 'open':
        return _open_entries(market, candidate)
    return np.array(sorted(_level_entries(market, candidate, 1) + _level_entries(market, candidate, -1)), int)
