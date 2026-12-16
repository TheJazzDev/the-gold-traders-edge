#!/usr/bin/env python3
"""
Trade protection study: does "close half at +X R, rest to entry" protect
the account, judged with exits on 15-minute candles?

Entries come from the live 1H strategy (EURUSD/GBPUSD ARLB with the EMA200
trend gate) run on Dukascopy 1H candles; each trade's exit is then re-walked
on Dukascopy M15 candles (and on 1H, for comparison) under each rule with
trading.protection.step. Knock-on effects on later entries (one open trade
at a time) are ignored. Results after mid costs, at 0.5% risk per trade.

Needs data from scripts/fetch_dukascopy.py. Run from packages/engine:
    venv/bin/python scripts/trade_protection_study.py
"""
import contextlib
import io
import sys
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / 'src'))

from backtesting.engine import TradeDirection, TradeStatus  # noqa: E402
from trading.protection import ProtectionRule, ProtectionState, step  # noqa: E402

RULES: Dict[str, ProtectionRule] = {
    'none (today)': ProtectionRule.OFF,
    'half @+0.5R, rest to entry': ProtectionRule(close_fraction=0.5, trigger_r=0.5, stop_r=0.0),
    'half @+0.7R, rest to entry': ProtectionRule(close_fraction=0.5, trigger_r=0.7, stop_r=0.0),
    'half @+1.0R, rest to entry': ProtectionRule(close_fraction=0.5, trigger_r=1.0, stop_r=0.0),
}
RISK_PCT = 0.5


def walk_on(candles: pd.DataFrame, trade, rule: ProtectionRule, bar: str) -> Optional[float]:
    """R of `trade` walked on `candles` (any timeframe) from the close of its
    `bar`-long entry candle. None when it never resolves (or expires first)."""
    direction = 'LONG' if trade.direction == TradeDirection.LONG else 'SHORT'
    risk = abs(trade.entry_price - trade.stop_loss)
    tp_r = abs(trade.take_profit - trade.entry_price) / risk
    start = trade.entry_time + pd.Timedelta(bar)
    end = trade.exit_time + pd.Timedelta(bar) if trade.status == TradeStatus.EXPIRED else None
    window = candles[candles.index >= start]
    if end is not None:
        window = window[window.index < end]
    state = ProtectionState()
    for high, low in zip(window['high'].to_numpy(), window['low'].to_numpy()):
        r = step(rule, state, direction, trade.entry_price, risk, tp_r, high=high, low=low)
        if r is not None:
            return r
    return None


SOURCE = 'mt5'  # 'mt5' (HFM history, scripts/import_mt5_history.py) or 'dukascopy'


def read_dukascopy(pair: str, timeframe: str) -> pd.DataFrame:
    """Candles from SOURCE (name kept for the scripts that import it)."""
    path = ENGINE / 'data' / 'processed' / f'{pair.lower()}_{timeframe}_{SOURCE}.csv'
    df = pd.read_csv(path, index_col=0, parse_dates=True)
    df.index = df.index.tz_localize(None) if df.index.tz is not None else df.index
    return df


def entries(pair: str, config_overrides: dict, tuned: dict):
    """Live-gated 1H trades for `pair` on Dukascopy 1H candles."""
    from backtesting.live_parity import PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func, run_on_window
    from signals.forex_session_strategy import ForexSessionStrategy
    sys.path.insert(0, str(ENGINE))
    import tune_forex_session_strategy as forex_tuner

    df = read_dukascopy(pair, '1h')
    strategy = ForexSessionStrategy(config={**tuned['config'], **config_overrides})
    warmup = forex_tuner.slice_warmup_candles(strategy.config)
    gated = live_gated_strategy_func(strategy, min_confidence=PRODUCTION_MIN_CONFIDENCE)
    with contextlib.redirect_stdout(io.StringIO()):
        result = run_on_window(df, df.index[warmup], gated, warmup=warmup, expiry_hours=tuned['expiry_hours'])
    return [t for t in result.trades if t.status != TradeStatus.CLOSED_MANUAL]


def outcomes(pair: str, trades, cost: float, train_end: pd.Timestamp) -> pd.DataFrame:
    """One row per trade: R after costs under each rule, on M15 and 1H exits."""
    m15, h1 = read_dukascopy(pair, '15m'), read_dukascopy(pair, '1h')
    rows = []
    for t in trades:
        cost_r = cost / abs(t.entry_price - t.stop_loss)
        row = {'symbol': pair, 'entry': t.entry_time, 'oos': t.entry_time >= train_end}
        for name, rule in RULES.items():
            for label, candles in (('m15', m15), ('h1', h1)):
                r = walk_on(candles, t, rule, '1h')
                row[f'{label}|{name}'] = None if r is None else r - cost_r
        rows.append(row)
    return pd.DataFrame(rows)


def stats(d: pd.DataFrame, col: str) -> str:
    x = d[['entry', col]].dropna().sort_values('entry')
    v = x[col].to_numpy()
    if len(v) == 0:
        return 'n=0'
    rng = np.random.default_rng(1)
    lo, hi = np.percentile(v[rng.integers(0, len(v), (4000, len(v)))].mean(1), [2.5, 97.5])
    pct = v * RISK_PCT
    eq = np.cumsum(pct)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    weeks = pd.Series(pct, index=x['entry']).groupby(x['entry'].dt.to_period('W').to_numpy()).sum()
    days = pd.Series(pct, index=x['entry']).groupby(x['entry'].dt.date.to_numpy()).sum()
    streak = best = 0
    for r in v:
        streak = streak + 1 if r < 0 else 0
        best = max(best, streak)
    return (f'n={len(v):>3} WR {(v > 0).mean():4.0%} {v.mean():+.3f}R/t (95% {lo:+.2f}..{hi:+.2f}) | '
            f'total {eq[-1]:+5.1f}%  maxDD {(peak - eq).max():4.1f}%  lowest {min(0.0, eq.min()):+5.1f}%  '
            f'worst day {days.min():+4.1f}%  losing wks {(weeks < 0).mean():3.0%}  streak {best}')


def report(title: str, d: pd.DataFrame) -> None:
    print(f'\n===== {title}')
    for name in RULES:
        for label in ('m15', 'h1'):
            col = f'{label}|{name}'
            print(f'  {label:3s} {name:28s} all : {stats(d, col)}')
            print(f'  {"":3s} {"":28s} test: {stats(d[d.oos], col)}')


def main():
    import json
    from profit_expectation import COSTS
    frames = []
    for pair, config in (('EURUSD', 'eurusd_1h.json'), ('GBPUSD', 'gbpusd_1h.json')):
        tuned = json.loads((ENGINE / 'tuned_configs' / config).read_text())
        train_end = pd.Timestamp(tuned['data_range']['train_end']).tz_localize(None)
        trades = entries(pair, {'htf_trend_filter': True}, tuned)
        frames.append(outcomes(pair, trades, COSTS['mid'][pair], train_end))
        report(pair, frames[-1])
    report('EURUSD + GBPUSD', pd.concat(frames))


if __name__ == '__main__':
    sys.path.insert(0, str(ENGINE / 'scripts'))
    main()
