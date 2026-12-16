#!/usr/bin/env python3
"""
Gold liquidity-sweep entry (2026-12-16, from the user's chart observation:
our stops sat just past obvious swings, price took them and reversed).

Rules fixed before any result was seen:
- 1H candles (HFM, scripts/import_mt5_history.py).
- Swing high: a candle whose high beats the 3 candles each side, confirmed
  (3 candles later), within the last 48 candles, and not taken out since.
- SHORT when the current candle's high goes above such a swing high and the
  candle closes back below it (the stops above were taken, price rejected).
  If several swings qualify, the highest one. LONG is the mirror at lows.
- Entry: the candle's close. Stop: the candle's extreme + buffer x ATR(56).
  Target: 2x the risk. Protection on (half at +0.5R, rest to entry).
  Expiry 72 market hours. One open trade at a time. A stop closer than
  0.3 ATR is skipped (too tight to survive the spread).
- Costs: entry candle's HFM spread + $0.10.
- Development: 2019-2022 only, four variants (trend filter off/on x stop
  buffer 0.2/0.5 ATR). Trend filter = the two conditions that separated
  gold winners from losers today: on our side of the 4H EMA50, and the last
  5 days (120 candles) already moving our way. The variant with the best
  2019-22 R/trade (min 150 trades) is the one tested.
- Test, once: 2023-2024 and 2025-2026. Pass: R/trade > 0 after costs in BOTH,
  and max drawdown <= 10% at 0.5% risk over 2023-2026.

Run from packages/engine:
    venv/bin/python scripts/gold_sweep_test.py develop
    venv/bin/python scripts/gold_sweep_test.py test "<variant name>"
"""
import contextlib
import io
import sys
from pathlib import Path
from typing import Optional, Tuple

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / 'src'))

LOOKBACK = 48
SWING_BARS = 3
ATR_PERIOD = 56
MIN_RISK_ATR = 0.3
EXPIRY_HOURS = 72
RR = 2.0
SLIPPAGE = 0.10
VARIANTS = {
    'no trend, buffer 0.2': (False, 0.2),
    'no trend, buffer 0.5': (False, 0.5),
    'trend, buffer 0.2': (True, 0.2),
    'trend, buffer 0.5': (True, 0.5),
}


def sweep_at(high: np.ndarray, low: np.ndarray, close: np.ndarray, i: int,
             lookback: int = LOOKBACK, swing_bars: int = SWING_BARS) -> Optional[Tuple[str, float]]:
    """('SHORT', swing high) / ('LONG', swing low) if candle i sweeps a
    confirmed, untaken swing and closes back inside; else None."""
    best_short, best_long = None, None
    first = max(swing_bars, i - lookback)
    for j in range(first, i - swing_bars):        # confirmed by candle j + swing_bars < i
        lo_w, hi_w = j - swing_bars, j + swing_bars + 1
        if high[j] == high[lo_w:hi_w].max() and (j + 1 >= i or high[j + 1:i].max() <= high[j]):
            if high[i] > high[j] and close[i] < high[j] and (best_short is None or high[j] > best_short):
                best_short = float(high[j])
        if low[j] == low[lo_w:hi_w].min() and (j + 1 >= i or low[j + 1:i].min() >= low[j]):
            if low[i] < low[j] and close[i] > low[j] and (best_long is None or low[j] < best_long):
                best_long = float(low[j])
    if best_short is not None and best_long is None:
        return 'SHORT', best_short
    if best_long is not None and best_short is None:
        return 'LONG', best_long
    return None  # none, or both sides swept by one huge candle


def load() -> pd.DataFrame:
    df = pd.read_csv(ENGINE / 'data' / 'processed' / 'xauusd_1h_mt5.csv', index_col=0, parse_dates=True)
    df.index = df.index.tz_localize(None) if df.index.tz is not None else df.index
    return df


def strategy_func(df: pd.DataFrame, use_trend: bool, buffer: float):
    from backtesting.engine import Signal, TradeDirection
    high, low, close = (df[c].to_numpy() for c in ('high', 'low', 'close'))
    prev = df['close'].shift()
    tr = pd.concat([df['high'] - df['low'], (df['high'] - prev).abs(), (df['low'] - prev).abs()], axis=1).max(axis=1)
    atr = tr.rolling(ATR_PERIOD).mean().to_numpy()
    h4 = df['close'].resample('4h').last().dropna()
    ema4 = h4.ewm(span=50, adjust=False).mean()
    # 4H EMA known at each 1H candle's close: the last completed 4H bar
    ema4_at = ema4.shift(1).reindex(df.index, method='ffill').to_numpy()
    move5d = (df['close'] - df['close'].shift(120)).to_numpy()

    def func(frame, idx):
        if idx < 200 or np.isnan(atr[idx]):
            return None
        found = sweep_at(high, low, close, idx)
        if found is None:
            return None
        direction, _ = found
        sign = 1 if direction == 'LONG' else -1
        if use_trend and not (sign * (close[idx] - ema4_at[idx]) > 0 and sign * move5d[idx] > 0):
            return None
        extreme = low[idx] if direction == 'LONG' else high[idx]
        stop = extreme - sign * buffer * atr[idx]
        risk = abs(close[idx] - stop)
        if risk < MIN_RISK_ATR * atr[idx]:
            return None
        return Signal(time=frame.index[idx], direction=TradeDirection.LONG if sign > 0 else TradeDirection.SHORT,
                      entry_price=close[idx], stop_loss=stop, take_profit=close[idx] + sign * RR * risk,
                      signal_name='gold_sweep', confidence=1.0)
    return func


def run(df: pd.DataFrame, variant: str, start: str, end: str) -> np.ndarray:
    from backtesting.engine import BacktestEngine, TradeStatus
    from trading.protection import ProtectionRule
    use_trend, buffer = VARIANTS[variant]
    func = strategy_func(df, use_trend, buffer)
    s, e = pd.Timestamp(start), pd.Timestamp(end)

    def windowed(frame, idx):
        return func(frame, idx) if s <= frame.index[idx] < e else None

    engine = BacktestEngine(initial_balance=10000, position_size_pct=0.5, protection=ProtectionRule())
    with contextlib.redirect_stdout(io.StringIO()):
        res = engine.run(df, windowed, max_open_trades=1, expiry_hours=EXPIRY_HOURS)
    return np.array([t.r_multiple - (df.loc[t.entry_time, 'spread'] * 0.01 + SLIPPAGE) / abs(t.entry_price - t.stop_loss)
                     for t in sorted(res.trades, key=lambda t: t.entry_time)
                     if t.status in (TradeStatus.CLOSED_TP, TradeStatus.CLOSED_SL) and s <= t.entry_time < e])


def summary(v: np.ndarray) -> str:
    if not len(v):
        return 'n=0'
    rng = np.random.default_rng(1)
    lo, hi = np.percentile(v[rng.integers(0, len(v), (4000, len(v)))].mean(1), [2.5, 97.5])
    eq = np.cumsum(v * 0.5)
    dd = (np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:] - eq).max()
    return (f'n={len(v):>3} WR {(v > 0).mean():4.0%} {v.mean():+.3f}R/t (95% {lo:+.2f}..{hi:+.2f}) '
            f'total {eq[-1]:+5.1f}% maxDD {dd:4.1f}%')


def main():
    df = load()
    if len(sys.argv) > 1 and sys.argv[1] == 'test':
        name = sys.argv[2]
        a, b = run(df, name, '2023-01-01', '2025-01-01'), run(df, name, '2025-01-01', '2027-01-01')
        both = np.concatenate([a, b])
        eq = np.cumsum(both * 0.5)
        dd = (np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:] - eq).max()
        print(f'TEST {name}\n  2023-24: {summary(a)}\n  2025-26: {summary(b)}\n  2023-26: {summary(both)}')
        ok = len(a) and len(b) and a.mean() > 0 and b.mean() > 0 and dd <= 10
        print('  -> PASS' if ok else '  -> FAIL')
        return
    print('DEVELOP 2019-2022 (0.5% risk, after costs)')
    for name in VARIANTS:
        print(f'  {name:22s} {summary(run(df, name, "2019-01-01", "2023-01-01"))}')


if __name__ == '__main__':
    main()
