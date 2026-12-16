"""What each candidate is compared with: the same level moved to a random
place, or for the session opens, the same entry at other times."""
from typing import Dict, Iterator

import numpy as np
import pandas as pd

from .entries import breakouts
from .indicators import Market
from .levels import Candidate, build_levels

NEAREST, FURTHEST = 1.0, 3.0  # units


def daily_shift(market: Market, seed: int) -> np.ndarray:
    """1 to 3 units up or down, drawn once a day."""
    rng = np.random.default_rng(seed)
    codes, days = pd.factorize(market.time // 1440)
    size = rng.uniform(NEAREST, FURTHEST, len(days)) * rng.choice([-1, 1], len(days))
    first = np.r_[True, codes[1:] != codes[:-1]]
    return size[codes] * market.unit[first][codes]


def fake_levels(market: Market, n: int = 10, seed: int = 0) -> Iterator[Dict[str, Candidate]]:
    for i in range(n):
        yield build_levels(market, daily_shift(market, seed * 1000 + i))


def matched_controls(market: Market, entries: np.ndarray, n: int = 10, seed: int = 0) -> np.ndarray:
    """For each entry, `n` breakouts from the same month, direction and range
    band (thirds of the month), at any other time."""
    rng = np.random.default_rng(seed)
    pool = np.setdiff1d(breakouts(market), entries)
    everything = np.r_[entries, pool]
    month = market.index[everything].to_period('M')
    unit = pd.Series(market.unit[everything])
    band = unit.groupby(np.asarray(month.astype(str))).rank(pct=True).mul(3).apply(np.ceil).to_numpy()
    keys = list(zip(month.astype(str), market.trend[everything], band))
    groups = pd.Series(pool).groupby(pd.Series(keys[len(entries):])).apply(np.array)
    picks = [rng.choice(groups[key], n) for key in keys[:len(entries)] if key in groups.index]
    return np.concatenate(picks) if picks else np.array([], int)
