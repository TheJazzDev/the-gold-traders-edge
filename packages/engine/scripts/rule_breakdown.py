#!/usr/bin/env python3
"""
Break the live strategies' backtest trades down by the conditions present at
entry, to see whether any condition separates winners from losers.

Replays exactly what profit_expectation.py replays (live gates + expiry,
CSV + fresh Yahoo), but records entry-time features for every signal.
Every split is shown for train and out-of-sample separately: a condition
only counts if it holds in both.

Run from packages/engine:
    venv/bin/python scripts/rule_breakdown.py --out trades_features.json [--reuse]
"""
import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / 'src'))
sys.path.insert(0, str(ENGINE / 'scripts'))

from backtesting.engine import TradeDirection  # noqa: E402
from backtesting.live_parity import live_gated_strategy_func, run_on_window  # noqa: E402
from analysis.trend_gate import ema_trend  # noqa: E402
from data.loader import GoldDataLoader  # noqa: E402
from data.realtime_feed import YahooFinanceDataFeed  # noqa: E402
from signals.forex_session_strategy import ForexSessionStrategy  # noqa: E402
from signals.gold_strategy import GoldStrategy  # noqa: E402
import tune_forex_session_strategy as forex_tuner  # noqa: E402
import tune_strategy as gold_tuner  # noqa: E402
from profit_expectation import MARKETS, COSTS, RESOLVED, YAHOO_CANDLES, _utc_naive  # noqa: E402


def load(symbol):
    csv, config_file = MARKETS[symbol]
    tuned = json.loads((ENGINE / config_file).read_text())
    with contextlib.redirect_stdout(io.StringIO()):
        history = _utc_naive(GoldDataLoader().load_from_csv(str(ENGINE / csv)))
        feed = YahooFinanceDataFeed(symbol=symbol, timeframe='1h', lookback_periods=YAHOO_CANDLES)
        feed.connect()
        fresh = _utc_naive(feed.get_latest_candles(count=YAHOO_CANDLES))
    fresh = fresh[fresh.index > history.index[-1]]
    return pd.concat([history, fresh[history.columns.intersection(fresh.columns)]]), tuned


def atr_series(df, period):
    prev = df['close'].shift()
    tr = pd.concat([df['high'] - df['low'], (df['high'] - prev).abs(), (df['low'] - prev).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def replay(symbol):
    df, tuned = load(symbol)
    gold = symbol == 'XAUUSD'
    if gold:
        strategy = GoldStrategy(config=tuned['config'])
        for name in strategy.rules_enabled:
            strategy.rules_enabled[name] = name in tuned['enabled_rules']
        warmup = gold_tuner.slice_warmup_candles(strategy.config)
    else:
        strategy = ForexSessionStrategy(config=tuned['config'])
        warmup = forex_tuner.slice_warmup_candles(strategy.config)

    cfg = strategy.config
    atr_all = atr_series(df, cfg['atr_period'])
    atr_pct = atr_all.rolling(24 * 60, min_periods=200).rank(pct=True)  # vol vs last ~60 days
    gated = live_gated_strategy_func(strategy)
    features = {}

    def recording(frame, idx):
        signal = gated(frame, idx)
        if signal is None:
            return None
        t = frame.index[idx]
        atr = float(atr_all.loc[t])
        long = signal.direction == TradeDirection.LONG
        trend = ema_trend(frame['close'].iloc[:idx + 1], ema_period=200, slope_candles=24)
        trend = str(getattr(trend, 'name', trend)).lower()
        f = {
            'direction': 'long' if long else 'short',
            'hour': t.hour, 'weekday': t.day_name()[:3],
            'stop_atr': abs(signal.entry_price - signal.stop_loss) / atr,
            'vol_pct': float(atr_pct.loc[t]) if pd.notna(atr_pct.loc[t]) else None,
            'ema200': 'with' if (trend.startswith('up') and long) or (trend.startswith('down') and not long)
                      else ('against' if trend.startswith(('up', 'down')) else 'flat'),
        }
        if gold:
            ob = strategy._detect_order_block(frame, idx)
            c = round(signal.confidence, 2)
            f['swing_trend_bonus'] = 'yes' if c in (0.70, 0.80) else 'no'
            f['reversal_candle'] = 'yes' if c in (0.65, 0.80) else 'no'
            f['ob_age'] = idx - ob['index']
            f['zone_atr'] = (ob['high'] - ob['low']) / atr
            cur = frame.iloc[idx]
            probe = cur['low'] if ob['type'] == 'bullish' else cur['high']
            # 0 = only tagged the near edge of the zone, 1 = reached the far edge
            depth = (ob['high'] - probe) if ob['type'] == 'bullish' else (probe - ob['low'])
            f['depth_into_zone'] = depth / (ob['high'] - ob['low']) if ob['high'] > ob['low'] else 0
            f['session'] = 'asia' if t.hour < 7 else 'london' if t.hour < 12 else 'newyork' if t.hour < 21 else 'late'
        else:
            win = frame.iloc[max(0, idx - cfg['lookback_candles']):idx]
            asian = win[[cfg['asian_hours_start'] <= x.hour < cfg['asian_hours_end'] for x in win.index]]
            hi, lo = asian['high'].max(), asian['low'].min()
            close = frame['close'].iloc[idx]
            f['asian_range_atr'] = (hi - lo) / atr
            f['breakout_atr'] = ((close - hi) if long else (lo - close)) / atr
            f['prev_day'] = 'up' if frame['close'].iloc[idx - 1] > frame['close'].iloc[max(0, idx - 24)] else 'down'
            f['with_prev_day'] = 'yes' if (f['prev_day'] == 'up') == long else 'no'
        features[t] = f
        return signal

    with contextlib.redirect_stdout(io.StringIO()):
        result = run_on_window(df, df.index[warmup], recording, warmup=warmup,
                               expiry_hours=tuned['expiry_hours'])

    train_end = pd.Timestamp(tuned['data_range']['train_end']).tz_localize(None)
    cost = COSTS['mid'][symbol]
    rows = []
    for t in result.trades:
        if t.status not in RESOLVED:
            continue
        f = features.get(t.entry_time)
        if f is None:
            continue
        sign = 1 if t.direction == TradeDirection.LONG else -1
        risk = abs(t.entry_price - t.stop_loss)
        r = sign * (t.exit_price - t.entry_price) / risk
        rows.append({'symbol': symbol, 'entry': str(t.entry_time), 'r': float(r),
                     'net': float(r - cost / risk), 'oos': bool(t.entry_time >= train_end), **f})
    return rows


def summarize(df, col, bins=None):
    data = df.copy()
    if bins:
        data[col] = pd.qcut(data[col], bins, duplicates='drop').astype(str)
    out = []
    for value, g in data.groupby(col):
        parts = []
        for label, sub in (('train', g[~g['oos']]), ('test', g[g['oos']])):
            if len(sub):
                parts.append(f"{label} n={len(sub):>3} WR {(sub['net'] > 0).mean():4.0%} {sub['net'].mean():+.2f}R/t")
            else:
                parts.append(f"{label} n=  0")
        out.append(f"    {str(value):<26} " + " | ".join(parts))
    return '\n'.join(out)


def report(rows):
    all_df = pd.DataFrame(rows)
    books = {
        'GOLD  Order Block Retest': (all_df[all_df.symbol == 'XAUUSD'],
                                     ['direction', 'swing_trend_bonus', 'reversal_candle', 'ema200', 'session', 'weekday'],
                                     ['ob_age', 'zone_atr', 'depth_into_zone', 'stop_atr', 'vol_pct']),
        'FX    Asian Range London Breakout (EUR+GBP)': (all_df[all_df.symbol != 'XAUUSD'],
                                     ['symbol', 'direction', 'ema200', 'with_prev_day', 'weekday'],
                                     ['asian_range_atr', 'breakout_atr', 'stop_atr', 'vol_pct']),
    }
    for name, (df, cats, nums) in books.items():
        tr, te = df[~df.oos], df[df.oos]
        print(f"\n===== {name} — all trades: train n={len(tr)} {tr.net.mean():+.2f}R/t | "
              f"test n={len(te)} {te.net.mean():+.2f}R/t (after mid costs)")
        for c in cats:
            print(f"  -- {c}\n{summarize(df, c)}")
        for c in nums:
            print(f"  -- {c} (thirds)\n{summarize(df.dropna(subset=[c]), c, bins=3)}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--out', required=True)
    p.add_argument('--reuse', action='store_true')
    a = p.parse_args()
    path = Path(a.out)
    if a.reuse:
        rows = json.loads(path.read_text())
    else:
        rows = sum((replay(s) for s in MARKETS), [])
        path.write_text(json.dumps(rows))
    report(rows)


if __name__ == '__main__':
    main()
