#!/usr/bin/env python3
"""
Session-based FX test (2026-12-16): does "quiet range, then a breakout as the
pair's own main session opens" work outside London?

Rules fixed before any result was seen (reviewed by the scalping session):
- ForexSessionStrategy defaults, EMA200 trend gate, live gates, one open
  trade, trade protection (half at +0.5R, rest to entry), no expiry.
- Sessions, no per-pair tuning:
    Tokyo    USDJPY EURJPY GBPJPY AUDUSD NZDUSD  UTC range 17-24, entry 00 UTC
             (Japan has no clock change). Monday 00:00 entries are skipped:
             the row lookback would join Friday's and Sunday's candles into
             one range across the weekend gap.
    New York USDCAD  New York local time: range 03-08, entry 08 (so the 08:30
             US data is always just after the entry candle opens)
    London   EURUSD GBPUSD  reference only, as live (UTC 00-07, entry 07)
- Costs per trade: the entry candle's real HFM median spread + 0.4 pip, plus
  overnight swap at HFM's current rates (scripts/mt5/ExportHistory.mq5
  swaps.csv), counted per server-time rollover (triple on the broker's
  triple day). Pass/fail is after swap.
- News filter (live skips NFP/FOMC): OFF in both periods; period B is also
  shown with it ON, for information only.
- Periods: A = 2019-2022, B = 2023-01 to 2026-12-16. Both are tests.
- Pass (all), counting 6 tested pairs:
    1. >= 50 trades in A and in B
    2. R/trade > 0 in A and in B
    3. combined A+B one-sided (1 - 0.05/6) bootstrap lower bound > 0
    4. period B book (EURUSD+GBPUSD + pair, 0.5% risk): profit / max DD not
       lower than without the pair, and worst day no worse than -1.5%
  Without period A data, a pass is "provisional" (paper signals only).
- Reported, not a pass rule: shorts whose stop would have been hit had the
  bar's spread been added (bid-only candles miss these).

Data: data/processed/<pair>_1h_mt5.csv (scripts/import_mt5_history.py).
Run from packages/engine:
    venv/bin/python scripts/session_fx_test.py
"""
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

from backtesting.engine import TradeDirection, TradeStatus  # noqa: E402
from backtesting.live_parity import PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func, run_on_window  # noqa: E402
from import_mt5_history import EXPORT  # noqa: E402
from signals.forex_session_strategy import ForexSessionStrategy  # noqa: E402
from trading.protection import ProtectionRule  # noqa: E402
import tune_forex_session_strategy as forex_tuner  # noqa: E402

TOKYO = {'asian_hours_start': 17, 'asian_hours_end': 24, 'entry_hour': 0, 'clock': 'UTC', 'skip_monday': True}
NEW_YORK = {'asian_hours_start': 3, 'asian_hours_end': 8, 'entry_hour': 8, 'clock': 'America/New_York',
            'skip_monday': False}
LONDON = {'asian_hours_start': 0, 'asian_hours_end': 7, 'entry_hour': 7, 'clock': 'UTC', 'skip_monday': False}
SESSIONS = {'USDJPY': TOKYO, 'EURJPY': TOKYO, 'GBPJPY': TOKYO, 'AUDUSD': TOKYO, 'NZDUSD': TOKYO,
            'USDCAD': NEW_YORK}
REFERENCES = {'EURUSD': LONDON, 'GBPUSD': LONDON}
TESTED = len(SESSIONS)
PERIOD_A = (pd.Timestamp('2019-01-01'), pd.Timestamp('2023-01-01'))
PERIOD_B = (pd.Timestamp('2023-01-01'), pd.Timestamp('2026-12-17'))
SLIPPAGE_PIPS = 0.4
RISK_PCT = 0.5
MIN_TRADES = 50
WORST_DAY_LIMIT = -1.5
SERVER_TZ = 'Europe/Athens'
STRATEGY_KEYS = ('asian_hours_start', 'asian_hours_end', 'entry_hour')


def point(pair: str) -> float:
    return 0.001 if pair.endswith('JPY') else 0.00001


def pip(pair: str) -> float:
    return 0.01 if pair.endswith('JPY') else 0.0001


def read(pair: str) -> pd.DataFrame:
    df = pd.read_csv(ENGINE / 'data' / 'processed' / f'{pair.lower()}_1h_mt5.csv', index_col=0, parse_dates=True)
    df.index = df.index.tz_localize(None) if df.index.tz is not None else df.index
    return df


def swaps() -> pd.DataFrame:
    return pd.read_csv(EXPORT / 'swaps.csv').set_index('symbol')


def rollovers(entry_utc: pd.Timestamp, exit_utc: pd.Timestamp, triple_day: int) -> int:
    """Swap nights charged between entry and exit: one per server-time
    midnight that starts Tuesday..Saturday, three for the one after the
    broker's triple day (MT5 weekday numbers, 3 = Wednesday)."""
    start = entry_utc.tz_localize('UTC').tz_convert(SERVER_TZ)
    end = exit_utc.tz_localize('UTC').tz_convert(SERVER_TZ)
    nights, day = 0, start.normalize() + pd.Timedelta(days=1)
    while day <= end:
        weekday = (day.dayofweek + 1) % 7  # pandas Mon=0 -> MT5 Sun=0
        if 2 <= weekday <= 6:  # midnights starting Tue..Sat
            nights += 3 if weekday == (triple_day + 1) % 7 else 1
        day += pd.Timedelta(days=1)
    return nights


def ask_stopouts(df: pd.DataFrame, t, pair: str) -> bool:
    """Short only: would the stop (moved to entry once protected) have been
    hit on some bar had the spread been added to the bid high?"""
    if t.direction != TradeDirection.SHORT:
        return False
    bars = df[(df.index > t.entry_time) & (df.index < t.exit_time)]
    for when, bar in bars.iterrows():
        stop = t.entry_price if t.protected_at is not None and when > t.protected_at else t.stop_loss
        if bar['high'] < stop <= bar['high'] + bar['spread'] * point(pair):
            return True
    return False


def trades(pair: str, session: dict, skip_news: bool = False) -> pd.DataFrame:
    utc = read(pair)
    df = utc.copy()
    if session['clock'] != 'UTC':
        local = df.index.tz_localize('UTC').tz_convert(session['clock']).tz_localize(None)
        df = df.set_axis(local)[~local.duplicated()]
    config = {**ForexSessionStrategy.DEFAULT_CONFIG, 'htf_trend_filter': True,
              **{k: session[k] for k in STRATEGY_KEYS}}
    strategy = ForexSessionStrategy(config=config)
    warmup = forex_tuner.slice_warmup_candles(strategy.config)
    gated = live_gated_strategy_func(strategy, min_confidence=PRODUCTION_MIN_CONFIDENCE, skip_news_days=skip_news)

    def func(frame, idx):
        if session['skip_monday'] and frame.index[idx].dayofweek == 0 and frame.index[idx].hour == 0:
            return None
        return gated(frame, idx)

    with contextlib.redirect_stdout(io.StringIO()):
        result = run_on_window(df, df.index[warmup], func, warmup=warmup, expiry_hours=None,
                               protection=ProtectionRule())
    swap = swaps().loc[pair]
    if int(swap['swap_mode']) != 1:  # SYMBOL_SWAP_MODE_POINTS
        raise SystemExit(f'{pair}: swap mode {swap["swap_mode"]} not handled (expected points)')

    def to_utc(ts):
        if session['clock'] == 'UTC':
            return ts
        return ts.tz_localize(session['clock'], ambiguous=False).tz_convert('UTC').tz_localize(None)

    rows = []
    for t in result.trades:
        if t.status not in (TradeStatus.CLOSED_TP, TradeStatus.CLOSED_SL):
            continue
        risk = abs(t.entry_price - t.stop_loss)
        entry, exit_ = to_utc(t.entry_time), to_utc(t.exit_time)
        cost = df.loc[t.entry_time, 'spread'] * point(pair) + SLIPPAGE_PIPS * pip(pair)
        rate = swap['swap_long'] if t.direction == TradeDirection.LONG else swap['swap_short']
        swap_r = rollovers(entry, exit_, int(swap['triple_day'])) * rate * point(pair) / risk
        rows.append({'pair': pair, 'entry': entry, 'r': t.r_multiple - cost / risk + swap_r, 'swap_r': swap_r,
                     'ask_stop': ask_stopouts(df, t, pair), 'short': t.direction == TradeDirection.SHORT})
    return pd.DataFrame(rows, columns=['pair', 'entry', 'r', 'swap_r', 'ask_stop', 'short'])


def in_period(d: pd.DataFrame, period) -> pd.DataFrame:
    return d[(d.entry >= period[0]) & (d.entry < period[1])]


def lower_bound(r: np.ndarray, alpha: float) -> float:
    rng = np.random.default_rng(20261216)
    means = r[rng.integers(0, len(r), (10000, len(r)))].mean(1)
    return float(np.percentile(means, 100 * alpha))


def book(d: pd.DataFrame) -> dict:
    x = d.sort_values('entry')
    pct = x['r'].to_numpy() * RISK_PCT
    eq = np.cumsum(pct)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    days = pd.Series(pct).groupby(x['entry'].dt.date.to_numpy()).sum()
    max_dd = (peak - eq).max()
    return {'total': eq[-1], 'max_dd': max_dd, 'worst_day': days.min(),
            'ratio': eq[-1] / max_dd if max_dd > 0 else float('inf')}


def describe(d: pd.DataFrame) -> str:
    if len(d) == 0:
        return 'n=  0'
    return f'n={len(d):>3} WR {(d.r > 0).mean():4.0%} {d.r.mean():+.3f}R/t (swap {d.swap_r.mean():+.3f})'


def main():
    refs = pd.concat([trades(p, s) for p, s in REFERENCES.items()])
    has_a = refs.entry.min() < PERIOD_A[1] - pd.Timedelta(days=365)
    print(f'Data from {refs.entry.min():%Y-%m-%d}; period A {"present" if has_a else "MISSING (passes are provisional)"}')
    base = book(in_period(refs, PERIOD_B))
    print(f'Reference book EURUSD+GBPUSD (London), period B: total {base["total"]:+.1f}% max DD {base["max_dd"]:.1f}% '
          f'profit/DD {base["ratio"]:.2f} worst day {base["worst_day"]:+.1f}%')
    for pair in REFERENCES:
        d = refs[refs.pair == pair]
        print(f'  {pair}  A: {describe(in_period(d, PERIOD_A))} | B: {describe(in_period(d, PERIOD_B))}')
    alpha = 0.05 / TESTED
    print(f'\n{TESTED} pairs tested; pass bar: one-sided {100 * (1 - alpha):.2f}% lower bound > 0, after costs and swap\n')
    for pair, session in SESSIONS.items():
        d = trades(pair, session)
        a, b = in_period(d, PERIOD_A), in_period(d, PERIOD_B)
        both = pd.concat([a, b])
        lb = lower_bound(both.r.to_numpy(), alpha) if len(both) else float('nan')
        with_pair = book(pd.concat([in_period(refs, PERIOD_B), b])) if len(b) else base
        checks = {
            'trades': len(a) >= MIN_TRADES and len(b) >= MIN_TRADES,
            'positive A and B': len(a) > 0 and len(b) > 0 and a.r.mean() > 0 and b.r.mean() > 0,
            'lower bound': lb > 0,
            'book': with_pair['ratio'] >= base['ratio'] - 1e-9 and with_pair['worst_day'] >= WORST_DAY_LIMIT,
        }
        failed = [k for k, ok in checks.items() if not ok]
        verdict = ('PASS' if has_a else 'PASS (provisional)') if not failed else 'fail: ' + ', '.join(failed)
        news_b = in_period(trades(pair, session, skip_news=True), PERIOD_B)
        shorts = d[d.short]
        name = 'Tokyo' if session is TOKYO else 'New York'
        print(f'{pair} ({name})\n'
              f'   A: {describe(a)}\n   B: {describe(b)}\n'
              f'   all {both.r.mean() if len(both) else float("nan"):+.3f}R/t, lower bound {lb:+.3f}; '
              f'book+pair B: profit/DD {with_pair["ratio"]:.2f}, worst day {with_pair["worst_day"]:+.1f}%\n'
              f'   info: B with news filter {describe(news_b)}; shorts stopped by the spread '
              f'{int(shorts.ask_stop.sum())}/{len(shorts)}\n'
              f'   -> {verdict}')


if __name__ == '__main__':
    main()
