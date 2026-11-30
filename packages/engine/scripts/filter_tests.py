#!/usr/bin/env python3
"""
Held-out test of candidate entry filters found by rule_breakdown.py.

Each variant replays the live worker (live gates + expiry, CSV + fresh Yahoo)
with one change, and is compared to the unchanged baseline on the train and
out-of-sample (after train_end) slices separately. Every variant of a symbol
starts on the same candle, so they see identical history.

Pass rule (strategy ledger, 2026-09-25): out-of-sample result improves AND
about 50+ out-of-sample trades. Results are R per trade after mid costs.

Usage (from packages/engine):
    venv/bin/python scripts/filter_tests.py
"""
import contextlib
import io
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / 'scripts'))

from rule_breakdown import load  # noqa: E402  (also sets up sys.path)
from backtesting.engine import TradeDirection  # noqa: E402
from backtesting.live_parity import (PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func,  # noqa: E402
                                     run_on_window)
from profit_expectation import COSTS, RESOLVED  # noqa: E402
from signals.forex_session_strategy import ForexSessionStrategy  # noqa: E402
from signals.gold_strategy import GoldStrategy  # noqa: E402
import tune_forex_session_strategy as forex_tuner  # noqa: E402
import tune_strategy as gold_tuner  # noqa: E402

NEW_YORK_HOURS = range(12, 21)  # candle open hour, UTC
RNG = np.random.default_rng(20261130)

# name -> (config overrides, min confidence, skip candle-open hours)
VARIANTS = {
    'XAUUSD': {
        'baseline': ({}, PRODUCTION_MIN_CONFIDENCE, ()),
        'skip New York hours': ({}, PRODUCTION_MIN_CONFIDENCE, NEW_YORK_HOURS),
        'confidence cutoff 0.55': ({}, 0.55, ()),
    },
    'EURUSD': {
        'baseline': ({}, PRODUCTION_MIN_CONFIDENCE, ()),
        'EMA200 trend filter (B4)': ({'htf_trend_filter': True}, PRODUCTION_MIN_CONFIDENCE, ()),
    },
    'GBPUSD': {
        'baseline': ({}, PRODUCTION_MIN_CONFIDENCE, ()),
        'EMA200 trend filter (B4)': ({'htf_trend_filter': True}, PRODUCTION_MIN_CONFIDENCE, ()),
    },
}


def build(symbol, tuned, overrides):
    config = {**tuned['config'], **overrides}
    if symbol == 'XAUUSD':
        strategy = GoldStrategy(config=config)
        for name in strategy.rules_enabled:
            strategy.rules_enabled[name] = name in tuned['enabled_rules']
        return strategy, gold_tuner.slice_warmup_candles(strategy.config)
    strategy = ForexSessionStrategy(config=config)
    return strategy, forex_tuner.slice_warmup_candles(strategy.config)


def run_variants(symbol):
    df, tuned = load(symbol)
    built = {name: build(symbol, tuned, v[0]) for name, v in VARIANTS[symbol].items()}
    warmup = max(w for _, w in built.values())
    train_end = pd.Timestamp(tuned['data_range']['train_end']).tz_localize(None)
    cost = COSTS['mid'][symbol]
    out = {}
    for name, (strategy, _) in built.items():
        _, min_conf, skip_hours = VARIANTS[symbol][name]
        gated = live_gated_strategy_func(strategy, min_confidence=min_conf)

        def func(frame, idx, gated=gated, skip_hours=skip_hours):
            if frame.index[idx].hour in skip_hours:
                return None
            return gated(frame, idx)

        with contextlib.redirect_stdout(io.StringIO()):
            result = run_on_window(df, df.index[warmup], func, warmup=warmup,
                                   expiry_hours=tuned['expiry_hours'])
        rows = []
        for t in result.trades:
            if t.status not in RESOLVED:
                continue
            sign = 1 if t.direction == TradeDirection.LONG else -1
            risk = abs(t.entry_price - t.stop_loss)
            rows.append({'entry': t.entry_time, 'symbol': symbol,
                         'net': sign * (t.exit_price - t.entry_price) / risk - cost / risk,
                         'oos': t.entry_time >= train_end})
        out[name] = pd.DataFrame(rows)
    return out


def stats(net):
    if len(net) == 0:
        return 'n=  0'
    loss = -net[net < 0].sum()
    pf = net[net > 0].sum() / loss if loss else float('inf')
    streak = best = 0
    for v in net:
        streak = streak + 1 if v < 0 else 0
        best = max(best, streak)
    means = net[RNG.integers(0, len(net), size=(4000, len(net)))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return (f'n={len(net):>3} WR {(net > 0).mean():4.0%} PF {pf:4.2f} {net.mean():+.2f}R/t '
            f'(95% {lo:+.2f}..{hi:+.2f}) total {net.sum():+5.1f}R  worst streak {best}')


def print_book(title, variants):
    print(f'\n===== {title}')
    for name, df in variants.items():
        df = df.sort_values('entry')
        print(f'  {name}')
        print(f'    train: {stats(df.loc[~df.oos, "net"].to_numpy())}')
        print(f'    test : {stats(df.loc[df.oos, "net"].to_numpy())}')


def main():
    results = {s: run_variants(s) for s in VARIANTS}
    print_book('XAUUSD  Order Block Retest', results['XAUUSD'])
    for s in ('EURUSD', 'GBPUSD'):
        print_book(f'{s}  Asian Range London Breakout', results[s])
    combined = {name: pd.concat([results['EURUSD'][name], results['GBPUSD'][name]])
                for name in VARIANTS['EURUSD']}
    print_book('EURUSD + GBPUSD combined', combined)


if __name__ == '__main__':
    main()
