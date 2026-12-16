#!/usr/bin/env python3
"""
Two ideas from the 2026-12-16 stop-loss review of live trades, tested on the
backtest with trade protection on (half at +0.5R, rest to entry, as live):

1. Wider stop. 4 of 10 live stop-outs went only 1.3-1.4R against before
   turning and reaching the target. Variants widen the stop k times (same
   money at risk, so a smaller position), keeping the target price, or
   keeping the target at 2x the new stop distance.
2. News filter. Two live stop-outs (EURUSD, GBPUSD, 2026-12-04) came at the
   13:30 UTC US jobs report. Variants skip entries on NFP/FOMC days, or
   close open trades at the price just before the release.

News calendar: NFP = first Friday of the month 08:30 New York; FOMC =
scheduled decision days 14:00 New York. Approximate (NFP is sometimes moved,
e.g. the 2025 shutdown); CPI is not included.

Replay as filter_tests.py (live gates + expiry, CSV + fresh Yahoo, mid costs).
Run from packages/engine:
    venv/bin/python scripts/stop_and_news_tests.py
"""
import contextlib
import io
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE / 'scripts'))

import filter_tests as ft  # noqa: E402  (sets up sys.path)
from backtesting.engine import BacktestEngine, Signal, TradeDirection, TradeStatus  # noqa: E402
from backtesting.live_parity import PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func  # noqa: E402
from profit_expectation import COSTS  # noqa: E402
from trading.protection import ProtectionRule  # noqa: E402

NY = ZoneInfo('America/New_York')
LIVE_OVERRIDES = {'XAUUSD': {}, 'EURUSD': {'htf_trend_filter': True}, 'GBPUSD': {'htf_trend_filter': True}}
RULE = ProtectionRule()
RISK_PCT = 0.5

FOMC_DAYS = [  # decision (second) day of each scheduled meeting
    '2023-02-01', '2023-03-22', '2023-05-03', '2023-06-14', '2023-07-26', '2023-09-20', '2023-11-01', '2023-12-13',
    '2024-01-31', '2024-03-20', '2024-05-01', '2024-06-12', '2024-07-31', '2024-09-18', '2024-11-07', '2024-12-18',
    '2025-01-29', '2025-03-19', '2025-05-07', '2025-06-18', '2025-07-30', '2025-09-17', '2025-10-29', '2025-12-10',
    '2026-01-28', '2026-03-18', '2026-04-29', '2026-06-17', '2026-07-29', '2026-09-16', '2026-10-28', '2026-12-09',
]


def _utc(day: date, hour: int, minute: int) -> pd.Timestamp:
    local = datetime.combine(day, time(hour, minute), tzinfo=NY)
    return pd.Timestamp(local.astimezone(ZoneInfo('UTC')).replace(tzinfo=None))


def news_releases(start: int = 2023, end: int = 2026) -> list:
    """UTC times of NFP and FOMC releases."""
    out = []
    for year in range(start, end + 1):
        for month in range(1, 13):
            first = date(year, month, 1)
            friday = first + timedelta(days=(4 - first.weekday()) % 7)
            out.append(_utc(friday, 8, 30))
    out += [_utc(date.fromisoformat(d), 14, 0) for d in FOMC_DAYS]
    return sorted(out)


RELEASES = news_releases()
RELEASE_DAYS = {r.date() for r in RELEASES}
RELEASE_CANDLES = {r.floor('1h') for r in RELEASES}  # the 1H candle the release falls in


def widen(signal: Signal, k: float, keep_target: bool) -> Signal:
    sign = 1 if signal.direction == TradeDirection.LONG else -1
    risk = abs(signal.entry_price - signal.stop_loss) * k
    tp = signal.take_profit if keep_target else signal.entry_price + sign * 2 * risk
    return Signal(time=signal.time, direction=signal.direction, entry_price=signal.entry_price,
                  stop_loss=signal.entry_price - sign * risk, take_profit=tp,
                  signal_name=signal.signal_name, confidence=signal.confidence, notes=signal.notes)


class NewsExitEngine(BacktestEngine):
    """Closes open trades at the open of the candle holding a release."""

    def check_and_close_trades(self, candle, current_time):
        if current_time in RELEASE_CANDLES:
            for trade in list(self.open_trades):
                sign = 1 if trade.direction == TradeDirection.LONG else -1
                risk = abs(trade.entry_price - trade.stop_loss)
                leg = sign * (candle['open'] - trade.entry_price) / risk
                state = trade.protection_state
                r = (state.banked_r + state.open_fraction * leg) if state and state.protected else leg
                trade.close(current_time, candle['open'], TradeStatus.CLOSED_MANUAL)
                trade.r_multiple, trade.notes = r, 'news exit'
                self.open_trades.remove(trade)
        super().check_and_close_trades(candle, current_time)


def run(df, start, func, warmup, expiry_hours, engine_cls=BacktestEngine):
    start_pos = df.index.get_loc(start)
    frame = df.iloc[max(0, start_pos - warmup):]

    def windowed(frame_df, idx):
        return None if frame_df.index[idx] < start else func(frame_df, idx)

    engine = engine_cls(initial_balance=10000, position_size_pct=2.0, protection=RULE)
    with contextlib.redirect_stdout(io.StringIO()):
        return engine.run(frame, windowed, max_open_trades=1, expiry_hours=expiry_hours)


VARIANTS = {
    'baseline (protection on)': dict(),
    'stop x1.25, same target': dict(k=1.25, keep_target=True),
    'stop x1.5, same target': dict(k=1.5, keep_target=True),
    'stop x1.5, target 2x new stop': dict(k=1.5, keep_target=False),
    'skip NFP/FOMC days': dict(skip_news_days=True),
    'close before NFP/FOMC': dict(news_exit=True),
}


def replay(symbol: str) -> pd.DataFrame:
    df, tuned = ft.load(symbol)
    strategy, warmup = ft.build(symbol, tuned, LIVE_OVERRIDES[symbol])
    gated = live_gated_strategy_func(strategy, min_confidence=PRODUCTION_MIN_CONFIDENCE)
    train_end = pd.Timestamp(tuned['data_range']['train_end']).tz_localize(None)
    cost = COSTS['mid'][symbol]
    rows = []
    for name, v in VARIANTS.items():
        def func(frame, idx, v=v):
            if v.get('skip_news_days') and frame.index[idx].date() in RELEASE_DAYS:
                return None
            signal = gated(frame, idx)
            if signal is not None and 'k' in v:
                signal = widen(signal, v['k'], v['keep_target'])
            return signal

        engine_cls = NewsExitEngine if v.get('news_exit') else BacktestEngine
        result = run(df, df.index[warmup], func, warmup, tuned['expiry_hours'], engine_cls)
        for t in result.trades:
            resolved = t.status in (TradeStatus.CLOSED_TP, TradeStatus.CLOSED_SL) or t.notes == 'news exit'
            if not resolved:
                continue
            rows.append({'variant': name, 'symbol': symbol, 'entry': t.entry_time, 'oos': t.entry_time >= train_end,
                         'r': t.r_multiple - cost / abs(t.entry_price - t.stop_loss),
                         'news_exit': t.notes == 'news exit'})
    return pd.DataFrame(rows)


def stats(d: pd.DataFrame) -> str:
    d = d.sort_values('entry')
    v = d['r'].to_numpy()
    if len(v) == 0:
        return 'n=0'
    rng = np.random.default_rng(20261216)
    lo, hi = np.percentile(v[rng.integers(0, len(v), (4000, len(v)))].mean(1), [2.5, 97.5])
    pct = v * RISK_PCT
    eq = np.cumsum(pct)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    weeks = pd.Series(pct).groupby(d['entry'].dt.to_period('W').to_numpy()).sum()
    days = pd.Series(pct).groupby(d['entry'].dt.date.to_numpy()).sum()
    return (f'n={len(v):>3} WR {(v > 0).mean():4.0%} {v.mean():+.3f}R/t (95% {lo:+.2f}..{hi:+.2f}) | '
            f'total {eq[-1]:+5.1f}% maxDD {(peak - eq).max():4.1f}% lowest {min(0.0, eq.min()):+5.1f}% '
            f'worst day {days.min():+4.1f}% losing wks {(weeks < 0).mean():3.0%}')


def report(title: str, d: pd.DataFrame) -> None:
    print(f'\n===== {title}')
    for name in VARIANTS:
        x = d[d.variant == name]
        extra = f'  ({int(x.news_exit.sum())} news exits)' if x.news_exit.any() else ''
        print(f'  {name:32s} all : {stats(x)}{extra}')
        print(f'  {"":32s} test: {stats(x[x.oos])}')


def main():
    results = {s: replay(s) for s in LIVE_OVERRIDES}
    report('EURUSD + GBPUSD (live)', pd.concat([results['EURUSD'], results['GBPUSD']]))
    report('XAUUSD (paused, for reference)', results['XAUUSD'])


if __name__ == '__main__':
    main()
