#!/usr/bin/env python3
"""
Screen more FX pairs for the Asian Range London Breakout, with trade protection.

Each pair runs the live setup exactly as EURUSD/GBPUSD do: ForexSessionStrategy's
default parameters (no sweep: see tune_forex_session_strategy.py and the
strategy ledger's methodology note), the EMA200 trend gate, live's gates, one
open trade at a time, and the protection rule (half at +0.5R, rest to entry)
inside the backtest engine. Candles: Dukascopy 1H (scripts/fetch_dukascopy.py
--hourly). Mid costs per pair below. The last 30% of candles is the test slice.

A pair passes when, on the test slice: R/trade > 0 with the 95% interval's
low end above -0.05, at least 50 trades (30-49 is reported as "thin"), and
adding it to EURUSD+GBPUSD does not deepen the book's max drawdown or worst
day at 0.5% risk per trade.

Run from packages/engine:
    venv/bin/python scripts/pair_screen.py [--rule-off]
"""
import argparse
import contextlib
import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / 'src'))
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / 'scripts'))

from backtesting.engine import TradeStatus  # noqa: E402
from backtesting.live_parity import PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func, run_on_window  # noqa: E402
from signals.forex_session_strategy import ForexSessionStrategy  # noqa: E402
from trade_protection_study import read_dukascopy  # noqa: E402
from trading.protection import ProtectionRule  # noqa: E402
import tune_forex_session_strategy as forex_tuner  # noqa: E402

LIVE_BOOK = ('EURUSD', 'GBPUSD')
CANDIDATES = ('EURGBP', 'EURJPY', 'GBPJPY', 'USDCHF', 'USDCAD', 'USDJPY', 'AUDUSD', 'NZDUSD')
# Round-trip spread + commission + slippage, price units (mid case).
SCREEN_COSTS = {
    'EURUSD': 0.00012, 'GBPUSD': 0.00014, 'EURGBP': 0.00015, 'EURJPY': 0.018, 'GBPJPY': 0.025,
    'USDCHF': 0.00016, 'USDCAD': 0.00016, 'USDJPY': 0.016, 'AUDUSD': 0.00014, 'NZDUSD': 0.00016,
}
RISK_PCT = 0.5
MIN_TEST_TRADES, THIN_TEST_TRADES = 50, 30


def replay(pair: str, rule: ProtectionRule) -> pd.DataFrame:
    df = read_dukascopy(pair, '1h')
    config = {**ForexSessionStrategy.DEFAULT_CONFIG, 'htf_trend_filter': True}
    strategy = ForexSessionStrategy(config=config)
    warmup = forex_tuner.slice_warmup_candles(strategy.config)
    gated = live_gated_strategy_func(strategy, min_confidence=PRODUCTION_MIN_CONFIDENCE)
    with contextlib.redirect_stdout(io.StringIO()):
        result = run_on_window(df, df.index[warmup], gated, warmup=warmup, expiry_hours=None, protection=rule)
    test_start = df.index[int(len(df) * 0.7)]
    rows = []
    for t in result.trades:
        if t.status not in (TradeStatus.CLOSED_TP, TradeStatus.CLOSED_SL):
            continue
        risk = abs(t.entry_price - t.stop_loss)
        rows.append({'symbol': pair, 'entry': t.entry_time, 'test': t.entry_time >= test_start,
                     'r': t.r_multiple - SCREEN_COSTS[pair] / risk})
    return pd.DataFrame(rows)


def interval(r: np.ndarray):
    rng = np.random.default_rng(20261216)
    return tuple(np.percentile(r[rng.integers(0, len(r), (4000, len(r)))].mean(1), [2.5, 97.5]))


def book(trades: pd.DataFrame) -> dict:
    x = trades.sort_values('entry')
    pct = x['r'].to_numpy() * RISK_PCT
    eq = np.cumsum(pct)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    days = pd.Series(pct).groupby(x['entry'].dt.date.to_numpy()).sum()
    return {'total': eq[-1], 'max_dd': (peak - eq).max(), 'worst_day': days.min()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--rule-off', action='store_true', help='screen without protection, for comparison')
    args = parser.parse_args()
    rule = ProtectionRule.OFF if args.rule_off else ProtectionRule()

    live = pd.concat([replay(p, rule) for p in LIVE_BOOK])
    base = book(live[live.test])
    print(f'Rule: {rule}')
    print(f'Live book test slice: total {base["total"]:+.1f}%  max DD {base["max_dd"]:.1f}%  '
          f'worst day {base["worst_day"]:+.1f}%\n')
    live_days = set(live['entry'].dt.date)

    for pair in LIVE_BOOK + CANDIDATES:
        try:
            d = replay(pair, rule)
        except FileNotFoundError:
            print(f'{pair}: no data (run fetch_dukascopy.py --hourly)')
            continue
        test = d[d.test]['r'].to_numpy()
        if len(test) == 0:
            print(f'{pair}: no test trades')
            continue
        lo, hi = interval(test)
        with_pair = book(pd.concat([live[live.test], d[d.test]])) if pair not in LIVE_BOOK else base
        overlap = np.mean([day in live_days for day in d['entry'].dt.date]) if pair not in LIVE_BOOK else 1.0
        enough = 'ok' if len(test) >= MIN_TEST_TRADES else ('thin' if len(test) >= THIN_TEST_TRADES else 'too few')
        safe = with_pair['max_dd'] <= base['max_dd'] + 1e-9 and with_pair['worst_day'] >= base['worst_day'] - 1e-9
        passed = test.mean() > 0 and lo > -0.05 and enough == 'ok' and safe and pair not in LIVE_BOOK
        verdict = 'live' if pair in LIVE_BOOK else ('PASS' if passed else 'fail')
        print(f'{pair}  all n={len(d):>3} {d["r"].mean():+.3f}R/t | test n={len(test):>3} ({enough}) '
              f'WR {(test > 0).mean():4.0%} {test.mean():+.3f}R/t (95% {lo:+.2f}..{hi:+.2f}) | '
              f'book+pair DD {with_pair["max_dd"]:.1f}% worst day {with_pair["worst_day"]:+.1f}% '
              f'same-day {overlap:4.0%} -> {verdict}')


if __name__ == '__main__':
    main()
