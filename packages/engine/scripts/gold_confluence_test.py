#!/usr/bin/env python3
"""
Gold Order Block Retest + a rejection-wick confluence (2026-12-17, user asked
for one more confluence on the order block).

Rules fixed before any result was seen:
- Base: live gold Order Block Retest (live gates and expiry), protection on,
  HFM 1H, cost = entry candle spread + $0.10, 0.5% risk.
- Rejection wick at the retest candle we enter on: for a buy, the lower wick
  (from the lower of open/close down to the low) is at least half the
  candle's range; for a sell, the upper wick. The level was tested and held.
  (In the level-sweep scan, a rejection wick beat close-only at every level.)
- Variants:
    WICK        order block + rejection wick
    WICK+MACRO  + the dollar and the 10-year real yield both moving the
                trade's way over 20 days (scripts/gold_macro_test.py, BOTH)
- Development 2019-2022: pass = >= 60 trades and a one-sided (1 - 0.05/2)
  bootstrap lower bound on R/trade > 0. The best passing variant is tested
  once: R/trade > 0 in 2023-24 and in 2025-26.

Run from packages/engine:
    venv/bin/python scripts/gold_confluence_test.py develop
    venv/bin/python scripts/gold_confluence_test.py test <WICK|WICK+MACRO>
"""
import contextlib
import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / 'scripts'))

from gold_macro_test import allowed, lower_bound, macro_bias, summary  # noqa: E402

VARIANTS = ('WICK', 'WICK+MACRO')


def rejection_wick(o: float, h: float, l: float, c: float, long: bool) -> bool:
    rng = h - l
    if rng <= 0:
        return False
    wick = (min(o, c) - l) if long else (h - max(o, c))
    return wick >= 0.5 * rng


def run(variant: str, start: str, end: str) -> np.ndarray:
    import filter_tests as ft
    from backtesting.engine import TradeDirection, TradeStatus
    from backtesting.live_parity import PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func, run_on_window
    from gold_loss_review import load
    from trading.protection import ProtectionRule
    _, tuned = ft.load('XAUUSD')
    h1 = load('1h')
    h1 = h1[h1.index < pd.Timestamp(end)]
    o, h, l, c = (h1[k].to_numpy() for k in ('open', 'high', 'low', 'close'))
    bias = macro_bias()
    strategy, warmup = ft.build('XAUUSD', tuned, {})
    gated = live_gated_strategy_func(strategy, min_confidence=PRODUCTION_MIN_CONFIDENCE)

    def func(frame, idx):
        s = gated(frame, idx)
        if s is None:
            return None
        long = s.direction == TradeDirection.LONG
        if not rejection_wick(o[idx], h[idx], l[idx], c[idx], long):
            return None
        if variant == 'WICK+MACRO' and not allowed(bias, 'BOTH', frame.index[idx], long):
            return None
        return s

    first = max(h1.index[h1.index >= pd.Timestamp(start)][0], h1.index[warmup])
    with contextlib.redirect_stdout(io.StringIO()):
        res = run_on_window(h1, first, func, warmup=warmup, expiry_hours=tuned['expiry_hours'],
                            protection=ProtectionRule())
    return np.array([t.r_multiple - (h1.loc[t.entry_time, 'spread'] * 0.01 + 0.10) / abs(t.entry_price - t.stop_loss)
                     for t in sorted(res.trades, key=lambda t: t.entry_time)
                     if t.status in (TradeStatus.CLOSED_TP, TradeStatus.CLOSED_SL)])


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'test':
        v = sys.argv[2]
        a, b = run(v, '2023-01-01', '2025-01-01'), run(v, '2025-01-01', '2027-01-01')
        print(f'TEST {v}\n  2023-24: {summary(a)}\n  2025-26: {summary(b)}')
        print('  -> PASS' if len(a) and len(b) and a.mean() > 0 and b.mean() > 0 else '  -> FAIL')
        return
    alpha = 0.05 / len(VARIANTS)
    print('DEVELOP 2019-2022 (protection on, after costs, 0.5% risk)')
    best = None
    for v in VARIANTS:
        r = run(v, '2019-01-01', '2023-01-01')
        lb = lower_bound(r, alpha) if len(r) > 1 else float('nan')
        ok = len(r) >= 60 and lb > 0
        print(f'  {v:11s} {summary(r)}  lower bound {lb:+.3f} {"PASS" if ok else ""}')
        if ok and (best is None or lb > best[1]):
            best = (v, lb)
    print(f'\nbest: {best[0]}' if best else '\nnone pass: nothing to test on 2023-2026')


if __name__ == '__main__':
    main()
