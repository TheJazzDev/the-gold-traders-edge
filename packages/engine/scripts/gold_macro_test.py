#!/usr/bin/env python3
"""
Gold direction from the dollar and US real interest rates (2026-12-17).

Gold Order Block Retest losses come mostly from betting against gold's bigger
move (scripts/gold_loss_review.py). Charts alone haven't fixed the direction
call, so this uses information charts don't have. Rules fixed before any
result was seen:
- Daily series: US dollar index (Yahoo DX-Y.NYB) and the 10-year real yield
  (FRED DFII10), data/processed/macro_*_daily.csv. At an entry, only values
  dated before the entry's UTC date are used (no peeking).
- Signal: change over the last 20 values. Gold-positive = falling; negative = rising.
- Variants: RY real yield only; DX dollar only; BOTH both agree (no trade
  when they disagree). Buy gold only when gold-positive, sell only when
  gold-negative.
- Applied as a filter on the live gold Order Block Retest (live gates and
  expiry, protection on), HFM 1H, cost = spread + $0.10, 0.5% risk.
- Development 2019-2022: pass = >= 100 trades and a one-sided
  (1 - 0.05/3) bootstrap lower bound on R/trade > 0. The best passing
  variant is tested once: R/trade > 0 in 2023-24 and in 2025-26.

Run from packages/engine:
    venv/bin/python scripts/gold_macro_test.py develop
    venv/bin/python scripts/gold_macro_test.py test <RY|DX|BOTH>
"""
import contextlib
import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / 'scripts'))
LOOKBACK = 20


def macro_bias() -> pd.DataFrame:
    """Per calendar date: +1 gold-positive, -1 gold-negative, per series,
    using only values dated before that date."""
    p = ENGINE / 'data' / 'processed'
    dxy = pd.read_csv(p / 'macro_dxy_daily.csv', index_col=0, parse_dates=True)['dxy']
    ry = pd.read_csv(p / 'macro_real_yield_daily.csv', index_col=0, parse_dates=True)['real_yield_10y']
    days = pd.date_range('2018-06-01', '2027-01-01', freq='D')
    out = pd.DataFrame(index=days)
    for name, s in (('DX', dxy), ('RY', ry)):
        change = s - s.shift(LOOKBACK)
        known = change.shift(1, freq='D')                 # a value dated D is usable from D+1
        out[name] = -np.sign(known.reindex(days, method='ffill'))  # falling -> gold-positive
    return out


def allowed(bias: pd.DataFrame, variant: str, when: pd.Timestamp, long: bool) -> bool:
    row = bias.loc[when.normalize()]
    want = 1 if long else -1
    if variant == 'BOTH':
        return row['DX'] == want and row['RY'] == want
    return row[variant] == want


def run(variant: str, start: str, end: str) -> np.ndarray:
    import filter_tests as ft
    from backtesting.engine import TradeDirection, TradeStatus
    from backtesting.live_parity import PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func, run_on_window
    from gold_loss_review import load
    from trading.protection import ProtectionRule
    _, tuned = ft.load('XAUUSD')
    h1 = load('1h')
    h1 = h1[h1.index < pd.Timestamp(end)]
    bias = macro_bias()
    strategy, warmup = ft.build('XAUUSD', tuned, {})
    gated = live_gated_strategy_func(strategy, min_confidence=PRODUCTION_MIN_CONFIDENCE)

    def func(frame, idx):
        s = gated(frame, idx)
        if s is None or variant == 'NONE':
            return s
        return s if allowed(bias, variant, frame.index[idx], s.direction == TradeDirection.LONG) else None

    first = max(h1.index[h1.index >= pd.Timestamp(start)][0], h1.index[warmup])
    with contextlib.redirect_stdout(io.StringIO()):
        res = run_on_window(h1, first, func, warmup=warmup, expiry_hours=tuned['expiry_hours'],
                            protection=ProtectionRule())
    return np.array([t.r_multiple - (h1.loc[t.entry_time, 'spread'] * 0.01 + 0.10) / abs(t.entry_price - t.stop_loss)
                     for t in sorted(res.trades, key=lambda t: t.entry_time)
                     if t.status in (TradeStatus.CLOSED_TP, TradeStatus.CLOSED_SL)])


def summary(v: np.ndarray) -> str:
    if not len(v):
        return 'n=0'
    eq = np.cumsum(v * 0.5)
    dd = (np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:] - eq).max()
    return f'n={len(v):>3} WR {(v > 0).mean():4.0%} {v.mean():+.3f}R/t total {eq[-1]:+5.1f}% maxDD {dd:4.1f}%'


def lower_bound(v: np.ndarray, alpha: float) -> float:
    rng = np.random.default_rng(20261217)
    return float(np.percentile(v[rng.integers(0, len(v), (10000, len(v)))].mean(1), 100 * alpha))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'test':
        v = sys.argv[2]
        a, b = run(v, '2023-01-01', '2025-01-01'), run(v, '2025-01-01', '2027-01-01')
        print(f'TEST {v}\n  2023-24: {summary(a)}\n  2025-26: {summary(b)}')
        print('  -> PASS' if len(a) and len(b) and a.mean() > 0 and b.mean() > 0 else '  -> FAIL')
        return
    alpha = 0.05 / 3
    print('DEVELOP 2019-2022 (protection on, after costs, 0.5% risk)')
    print(f'  {"no filter":9s} {summary(run("NONE", "2019-01-01", "2023-01-01"))}')
    best = None
    for v in ('RY', 'DX', 'BOTH'):
        r = run(v, '2019-01-01', '2023-01-01')
        lb = lower_bound(r, alpha) if len(r) > 1 else float('nan')
        ok = len(r) >= 100 and lb > 0
        print(f'  {v:9s} {summary(r)}  lower bound {lb:+.3f} {"PASS" if ok else ""}')
        if ok and (best is None or lb > best[1]):
            best = (v, lb)
    print(f'\nbest: {best[0]}' if best else '\nnone pass: nothing to test on 2023-2026')


if __name__ == '__main__':
    main()
