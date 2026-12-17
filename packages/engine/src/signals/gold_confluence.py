"""
Extra confluences for gold Order Block Retest (2026-12-17).

Gold's losses came mostly from trading against its bigger move. On
2019-2022, requiring (a) a rejection wick on the entry candle and (b) the US
dollar and the 10-year real yield both moving the trade's way over 20 days
took the strategy from -0.064 to +0.011 R/trade (101 trades): the first
version above zero, not yet proven (strategy-ledger.md). It runs on the demo
to collect live evidence.

Both checks are off by default in GoldStrategy and switched on for the live
gold worker. The macro check fails closed: no data, no gold trade.
"""
import io
import logging
import urllib.request
from typing import Callable, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

LOOKBACK = 20
FRED_REAL_YIELD = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10'
DOLLAR_INDEX = 'DX-Y.NYB'


def rejection_wick(o: float, h: float, l: float, c: float, long: bool) -> bool:
    """The entry candle tested the level and was pushed back: for a buy the
    lower wick, for a sell the upper wick, is at least half the candle."""
    rng = h - l
    if rng <= 0:
        return False
    wick = (min(o, c) - l) if long else (h - max(o, c))
    return wick >= 0.5 * rng


def bias_table(dxy: pd.Series, real_yield: pd.Series, lookback: int = LOOKBACK) -> pd.DataFrame:
    """Per calendar day: +1 gold-positive (series falling over `lookback`
    values), -1 gold-negative, NaN unknown. Only values dated before the day
    are used: a value dated D counts from D+1."""
    start = min(dxy.index.min(), real_yield.index.min()).normalize()
    end = max(dxy.index.max(), real_yield.index.max()).normalize() + pd.Timedelta(days=7)
    days = pd.date_range(start, end, freq='D')
    out = pd.DataFrame(index=days)
    for name, s in (('DX', dxy), ('RY', real_yield)):
        s = s.sort_index()
        s.index = pd.DatetimeIndex(s.index).normalize()
        change = s - s.shift(lookback)
        known = change.shift(1, freq='D')
        out[name] = -np.sign(known.reindex(days, method='ffill'))
    return out


class MacroBias:
    """Answers "may gold be bought / sold at this time?" from the dollar and
    real-yield trend. `loader()` returns (dollar index, real yield) daily
    series; the table is rebuilt at most once per UTC day."""

    def __init__(self, loader: Callable[[], Tuple[pd.Series, pd.Series]]):
        self.loader = loader
        self._table: Optional[pd.DataFrame] = None
        self._built_for: Optional[pd.Timestamp] = None

    def allows(self, when, long: bool) -> bool:
        day = pd.Timestamp(when)
        day = (day.tz_convert('UTC').tz_localize(None) if day.tzinfo else day).normalize()
        try:
            if self._table is None or self._built_for != day:
                self._table = bias_table(*self.loader())
                self._built_for = day
            row = self._table.loc[day]
        except Exception as e:
            logger.error(f"Gold macro filter: no data ({e}); no gold trade")
            return False
        want = 1 if long else -1
        return bool(row['DX'] == want and row['RY'] == want)


def live_loader() -> Tuple[pd.Series, pd.Series]:
    """Dollar index from Yahoo, 10-year real yield from FRED (both daily)."""
    import yfinance as yf
    dxy = yf.Ticker(DOLLAR_INDEX).history(period='6mo', interval='1d')['Close']
    dxy.index = dxy.index.tz_localize(None) if dxy.index.tz is not None else dxy.index
    raw = urllib.request.urlopen(FRED_REAL_YIELD, timeout=30).read().decode()
    ry = pd.read_csv(io.StringIO(raw))
    ry.columns = ['date', 'value']
    ry['value'] = pd.to_numeric(ry['value'], errors='coerce')
    ry = ry.dropna()
    real_yield = pd.Series(ry['value'].to_numpy(), index=pd.to_datetime(ry['date']))
    if len(dxy) < LOOKBACK + 2 or len(real_yield) < LOOKBACK + 2:
        raise RuntimeError('too little macro history')
    return dxy, real_yield.tail(250)
