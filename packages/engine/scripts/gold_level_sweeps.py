#!/usr/bin/env python3
"""
Which gold levels give a real liquidity sweep? (2026-12-17)

The user saw a sweep on a chart but has no rule for which levels matter, so
the data is asked instead. Rules fixed before any result was seen:

Levels (gold trading day starts 22:00 UTC = 17:00 New York):
  PD   previous trading day's high / low
  AS   today's Asian session high / low (22:00-07:00 UTC), swept 07:00-21:00
  PW   previous week's high / low
  RN   round numbers, multiples of $50
  SW   any 1H swing (3 candles each side, last 48 h): the reference that
       already failed (scripts/gold_sweep_test.py)
A sweep: a 1H candle trades beyond a level that had not been traded beyond
since it formed (today, for RN: the previous candle closed on the near side),
and closes back on the near side. First sweep of each level only.
Confirmation:
  close   the close back inside is enough
  wick    and the rejection wick (beyond the candle body, on the swept side)
          is at least half the candle's range
Trade per event (events scored independently, not one-at-a-time): entry at
the sweep candle's close, stop = sweep extreme + 0.2 ATR(56), target 2x
risk, walked on 1H candles (stop first if both in one candle), 72 h limit
(closed at the last close), cost = spread + $0.10. Stops under 0.3 ATR skipped.

Development: 2019-2022. 10 combinations, so the bar is a one-sided
(1 - 0.05/10) bootstrap lower bound > 0 on R/trade, with >= 80 events. If
any pass, the best (highest lower bound) is tested once on 2023-2026: pass =
R/trade > 0 in 2023-24 and 2025-26.

Run from packages/engine:
    venv/bin/python scripts/gold_level_sweeps.py develop
    venv/bin/python scripts/gold_level_sweeps.py test "<level> <confirmation>"
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
ATR_PERIOD = 56
STOP_BUFFER_ATR = 0.2
MIN_RISK_ATR = 0.3
RR = 2.0
HOLD_HOURS = 72
SLIPPAGE = 0.10
COMBOS = [f'{lv} {cf}' for lv in ('PD', 'AS', 'PW', 'RN', 'SW') for cf in ('close', 'wick')]


def load() -> pd.DataFrame:
    df = pd.read_csv(ENGINE / 'data' / 'processed' / 'xauusd_1h_mt5.csv', index_col=0, parse_dates=True)
    df.index = df.index.tz_localize(None) if df.index.tz is not None else df.index
    return df


def trading_day(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return (index + pd.Timedelta(hours=2)).normalize()


def wick_ok(o, h, l, c, short: bool) -> bool:
    rng = h - l
    if rng <= 0:
        return False
    wick = h - max(o, c) if short else min(o, c) - l
    return wick >= 0.5 * rng


def find_events(df: pd.DataFrame) -> pd.DataFrame:
    """Every first sweep of every level, with both confirmations recorded."""
    o, h, l, c = (df[k].to_numpy() for k in ('open', 'high', 'low', 'close'))
    idx = df.index
    day = trading_day(idx)
    hour = idx.hour
    days = pd.Series(np.arange(len(df)), index=idx).groupby(day)
    day_hi = df['high'].groupby(day).max()
    day_lo = df['low'].groupby(day).min()
    week = (day - pd.to_timedelta(day.dayofweek, unit='D'))
    wk_hi = df['high'].groupby(week).max()
    wk_lo = df['low'].groupby(week).min()
    day_list = day_hi.index
    events = []

    def add(i, level, kind, short):
        events.append({'i': i, 'time': idx[i], 'level': kind, 'short': short, 'price': level,
                       'wick': wick_ok(o[i], h[i], l[i], c[i], short)})

    for d, rows in days:
        rows = rows.to_numpy()
        pos = day_list.get_loc(d)
        levels = {}
        if pos > 0:
            prev = day_list[pos - 1]
            levels['PD'] = (day_hi[prev], day_lo[prev])
        wk = d - pd.Timedelta(days=d.dayofweek)
        prev_wk = wk - pd.Timedelta(days=7)
        if prev_wk in wk_hi.index:
            levels['PW'] = (wk_hi[prev_wk], wk_lo[prev_wk])
        for kind, (hi_lv, lo_lv) in levels.items():
            done_hi = done_lo = False
            for i in rows:
                if not done_hi and h[i] > hi_lv:
                    done_hi = True
                    if c[i] < hi_lv:
                        add(i, hi_lv, kind, True)
                if not done_lo and l[i] < lo_lv:
                    done_lo = True
                    if c[i] > lo_lv:
                        add(i, lo_lv, kind, False)
        # Asian range: candles of this trading day before 07:00 UTC
        asian = [i for i in rows if hour[i] >= 22 or hour[i] < 7]
        later = [i for i in rows if 7 <= hour[i] < 21]
        if len(asian) >= 5 and later:
            a_hi, a_lo = h[asian].max(), l[asian].min()
            done_hi = done_lo = False
            for i in later:
                if not done_hi and h[i] > a_hi:
                    done_hi = True
                    if c[i] < a_hi:
                        add(i, a_hi, 'AS', True)
                if not done_lo and l[i] < a_lo:
                    done_lo = True
                    if c[i] > a_lo:
                        add(i, a_lo, 'AS', False)
    # round numbers ($50): previous close on the near side, poke through, close back
    for i in range(1, len(df)):
        above = np.ceil(c[i - 1] / 50) * 50
        below = np.floor(c[i - 1] / 50) * 50
        if h[i] > above > c[i] and c[i - 1] < above:
            add(i, above, 'RN', True)
        if l[i] < below < c[i] and c[i - 1] > below:
            add(i, below, 'RN', False)
    # any 1H swing, the failed reference (same detector as gold_sweep_test.py)
    sys.path.insert(0, str(ENGINE / 'scripts'))
    from gold_sweep_test import sweep_at
    for i in range(60, len(df)):
        found = sweep_at(h, l, c, i)
        if found:
            add(i, found[1], 'SW', found[0] == 'SHORT')
    return pd.DataFrame(events)


def score(df: pd.DataFrame, ev: pd.DataFrame) -> pd.DataFrame:
    h, l, c = (df[k].to_numpy() for k in ('high', 'low', 'close'))
    prev = df['close'].shift()
    tr = pd.concat([df['high'] - df['low'], (df['high'] - prev).abs(), (df['low'] - prev).abs()], axis=1).max(axis=1)
    atr = tr.rolling(ATR_PERIOD).mean().to_numpy()
    spread = df['spread'].to_numpy()
    out = []
    for e in ev.itertuples():
        i = e.i
        if np.isnan(atr[i]):
            continue
        sign = -1 if e.short else 1
        entry = c[i]
        stop = (h[i] if e.short else l[i]) - sign * STOP_BUFFER_ATR * atr[i]
        risk = abs(entry - stop)
        if risk < MIN_RISK_ATR * atr[i]:
            continue
        target = entry + sign * RR * risk
        r = None
        last = min(len(df) - 1, i + HOLD_HOURS)
        for j in range(i + 1, last + 1):
            worst = l[j] if not e.short else h[j]
            best = h[j] if not e.short else l[j]
            if sign * (worst - stop) <= 0:
                r = -1.0
                break
            if sign * (best - target) >= 0:
                r = RR
                break
        if r is None:
            r = sign * (c[last] - entry) / risk
        r -= (spread[i] * 0.01 + SLIPPAGE) / risk
        out.append({'time': e.time, 'combo_close': f'{e.level} close', 'wick': e.wick, 'level': e.level, 'r': r})
    return pd.DataFrame(out)


def combo_rows(scored: pd.DataFrame, combo: str) -> np.ndarray:
    level, conf = combo.split()
    x = scored[scored.level == level]
    if conf == 'wick':
        x = x[x.wick]
    return x.sort_values('time').r.to_numpy()


def lower_bound(v: np.ndarray, alpha: float) -> float:
    rng = np.random.default_rng(20261217)
    return float(np.percentile(v[rng.integers(0, len(v), (10000, len(v)))].mean(1), 100 * alpha))


def describe(v: np.ndarray) -> str:
    if not len(v):
        return 'n=   0'
    return f'n={len(v):>4} WR {(v > 0).mean():4.0%} {v.mean():+.3f}R/t'


def main():
    df = load()
    scored = score(df, find_events(df))
    alpha = 0.05 / len(COMBOS)
    if len(sys.argv) > 1 and sys.argv[1] == 'test':
        combo = sys.argv[2]
        a = combo_rows(scored[(scored.time >= '2023-01-01') & (scored.time < '2025-01-01')], combo)
        b = combo_rows(scored[scored.time >= '2025-01-01'], combo)
        print(f'TEST {combo}\n  2023-24: {describe(a)}\n  2025-26: {describe(b)}')
        print('  -> PASS' if len(a) and len(b) and a.mean() > 0 and b.mean() > 0 else '  -> FAIL')
        return
    dev = scored[(scored.time >= '2019-01-01') & (scored.time < '2023-01-01')]
    print(f'DEVELOP 2019-2022: per sweep, after costs; bar = one-sided {100 * (1 - alpha):.1f}% lower bound > 0, n >= 80')
    best = None
    for combo in COMBOS:
        v = combo_rows(dev, combo)
        lb = lower_bound(v, alpha) if len(v) >= 2 else float('nan')
        ok = len(v) >= 80 and lb > 0
        print(f'  {combo:9s} {describe(v)}  lower bound {lb:+.3f}  {"PASS" if ok else ""}')
        if ok and (best is None or lb > best[1]):
            best = (combo, lb)
    print(f'\nbest: {best[0]}' if best else '\nnone pass: nothing to test on 2023-2026')


if __name__ == '__main__':
    main()
