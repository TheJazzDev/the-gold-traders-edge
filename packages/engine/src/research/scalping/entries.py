"""From a level to entries: touch, then a candle that closes back in the
trend's direction, then in at the next open."""
import numpy as np

from .indicators import Market
from .levels import Candidate

TOUCH, AWAY = 0.1, 1.0        # units
ENTRY_MINUTES = 5             # from the touch to the confirming candle
LOOK_BACK, BLOCK = 1440, 60   # minutes searched for the last time price was away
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
    sweep = candidate.kind == 'sweep'
    near = 0.0 if sweep else TOUCH * market.unit
    with np.errstate(invalid='ignore'):
        reached = low < level if sweep else low <= level + near
        fresh = np.r_[False, low[:-1] > (level + near)[1:]]
    visits = np.flatnonzero(reached & fresh & (market.trend == side) & np.isfinite(market.unit))
    visits = visits[_came_from_away(close, low, visits, (level + near)[visits],
                                    (level + AWAY * market.unit)[visits])]
    limit = SWEEP_CANDLES * candidate.minutes if sweep else ENTRY_MINUTES
    entries = [_confirmed(market, side, i, limit, opened, close, level[i]) for i in visits]
    return [entry for entry in entries if entry >= 0]


def _came_from_away(close, low, visits, touch_price, away_price) -> np.ndarray:
    """For each visit, looking back: did price last close at `away_price` or
    better more recently than it last touched `touch_price`?"""
    result = np.zeros(len(visits), bool)
    waiting = np.arange(len(visits))
    for start in range(1, LOOK_BACK, BLOCK):
        if len(waiting) == 0:
            break
        back = visits[waiting][:, None] - np.arange(start, start + BLOCK)
        exists, back = back >= 0, np.maximum(back, 0)
        away = exists & (close[back] >= away_price[waiting][:, None])
        touched = exists & (low[back] <= touch_price[waiting][:, None])
        first_away = np.where(away.any(1), away.argmax(1), BLOCK)
        first_touch = np.where(touched.any(1), touched.argmax(1), BLOCK)
        result[waiting] = first_away < first_touch
        waiting = waiting[(first_away == BLOCK) & (first_touch == BLOCK) & exists.all(1)]
    return result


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
