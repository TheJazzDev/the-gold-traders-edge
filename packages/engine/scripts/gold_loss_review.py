#!/usr/bin/env python3
"""
Why do gold Order Block Retest trades lose? (2026-12-16, user's question)

For each resolved gold signal (live paper record, or a backtest replay), on
HFM's own candles:
- best excursion before the stop (R)
- where the stop sat relative to the nearest swing high (short) / low (long)
  before entry: "at the liquidity" when the stop is just beyond that swing
  (0..STOP_NEAR_SWING_ATR ATR past it), since that is where resting stops sit
- after a stop-out: how far price went past the stop (R) before reaching the
  target, and whether it reached the target within FOLLOW_HOURS
Classes for losers:
  sweep     - stopped, went at most SWEEP_MAX_R past the stop, then hit the target
  late      - stopped, reached the target only after going further against
  wrong     - stopped, never reached the target within FOLLOW_HOURS

Signal levels come from Yahoo GC=F; HFM spot sits at an offset, so HFM
candles are shifted to the signal's entry at the entry candle's close.

Run from packages/engine:
    venv/bin/python scripts/gold_loss_review.py live      # paper signals (signals JSON)
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
SWING_BARS = 3            # pivot: higher/lower than 3 bars each side (1H)
SWING_LOOKBACK = 72       # hours before entry to look for the swing
STOP_NEAR_SWING_ATR = 0.6
SWEEP_MAX_R = 0.6
FOLLOW_HOURS = 48
ATR_PERIOD = 56


def load(tf: str) -> pd.DataFrame:
    df = pd.read_csv(ENGINE / 'data' / 'processed' / f'xauusd_{tf}_mt5.csv', index_col=0, parse_dates=True)
    df.index = df.index.tz_localize(None) if df.index.tz is not None else df.index
    return df


def atr(df: pd.DataFrame, period: int) -> pd.Series:
    prev = df['close'].shift()
    tr = pd.concat([df['high'] - df['low'], (df['high'] - prev).abs(), (df['low'] - prev).abs()], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def swing_levels(h1: pd.DataFrame, before: pd.Timestamp, long: bool) -> list:
    """Pivot lows (long) or highs (short) in the lookback window, confirmed before `before`."""
    w = h1[(h1.index < before) & (h1.index >= before - pd.Timedelta(hours=SWING_LOOKBACK))]
    col = 'low' if long else 'high'
    vals = w[col].to_numpy()
    out = []
    for i in range(SWING_BARS, len(vals) - SWING_BARS):
        window = vals[i - SWING_BARS:i + SWING_BARS + 1]
        if (long and vals[i] == window.min()) or (not long and vals[i] == window.max()):
            out.append(vals[i])
    return out


def review(entry_time, direction, entry, stop, target, h1, m15, a1) -> dict:
    long = direction == 'LONG'
    sign = 1 if long else -1
    risk = abs(entry - stop)
    close_at = entry_time + pd.Timedelta(hours=1)
    ref = m15[m15.index < close_at]
    shift = entry - ref['close'].iloc[-1] if len(ref) else 0.0
    m = m15[m15.index >= close_at].copy()
    m[['high', 'low', 'close']] += shift
    h = h1.copy()
    h[['high', 'low', 'close']] += shift

    # stop vs nearest swing on the stop side
    swings = swing_levels(h, close_at, long)
    beyond_entry = [s for s in swings if (s < entry if long else s > entry)]
    a = a1[a1.index < close_at].iloc[-1]
    if beyond_entry:
        nearest = max(beyond_entry) if long else min(beyond_entry)  # first liquidity pool past entry
        gap_atr = sign * (nearest - stop) / a                         # >0: stop beyond the swing
    else:
        nearest, gap_atr = None, np.nan

    hit_stop = (m['low'] <= stop) if long else (m['high'] >= stop)
    hit_target = (m['high'] >= target) if long else (m['low'] <= target)
    first_stop = m.index[hit_stop.to_numpy()][0] if hit_stop.any() else None
    first_target = m.index[hit_target.to_numpy()][0] if hit_target.any() else None
    stopped = first_stop is not None and (first_target is None or first_stop <= first_target)
    before = m[m.index < first_stop] if stopped else m
    fav = ((before['high'] - entry) if long else (entry - before['low'])) / risk
    out = {'entry_time': entry_time, 'direction': direction, 'stopped': stopped,
           'mfe_r': float(fav.max()) if len(fav) else 0.0, 'stop_vs_swing_atr': gap_atr,
           'stop_at_liquidity': bool(0 <= gap_atr <= STOP_NEAR_SWING_ATR) if nearest is not None else False,
           'hour': entry_time.hour}
    if stopped:
        after = m[(m.index >= first_stop) & (m.index < first_stop + pd.Timedelta(hours=FOLLOW_HOURS))]
        tp_after = after[(after['high'] >= target) if long else (after['low'] <= target)]
        until = after[after.index <= tp_after.index[0]] if len(tp_after) else after
        past = ((stop - until['low']) if long else (until['high'] - stop)).max() / risk
        out.update(past_stop_r=float(max(past, 0.0)), target_after=len(tp_after) > 0,
                   hours_to_target=(tp_after.index[0] - first_stop).total_seconds() / 3600 if len(tp_after) else None)
        out['class'] = ('sweep' if len(tp_after) and past <= SWEEP_MAX_R
                        else 'late' if len(tp_after) else 'wrong')
    return out


def live():
    signals = json.load(open(sys.argv[2] if len(sys.argv) > 2 else
                             '/private/tmp/claude-501/s/807892104563/scratchpad/gold_signals.json'))
    h1, m15 = load('1h'), load('15m')
    a1 = atr(h1, ATR_PERIOD)
    rows = []
    for s in signals:
        if s['status'] not in ('closed_sl', 'closed_tp'):
            continue
        r = review(pd.Timestamp(s['timestamp']), s['direction'].upper(), s['entry_price'], s['stop_loss'],
                   s['take_profit'], h1, m15, a1)
        r.update(id=s['id'], ref=s.get('reference_id'), status=s['status'])
        rows.append(r)
    return pd.DataFrame(rows).sort_values('entry_time')


if __name__ == '__main__' and (len(sys.argv) < 2 or sys.argv[1] == 'live'):
    d = live()
    pd.set_option('display.width', 220)
    cols = ['ref', 'entry_time', 'direction', 'status', 'mfe_r', 'stop_vs_swing_atr', 'stop_at_liquidity',
            'class', 'past_stop_r', 'hours_to_target']
    print(d[[c for c in cols if c in d]].to_string(index=False, float_format=lambda x: f'{x:.2f}'))
    losers = d[d.status == 'closed_sl']
    print(f'\nlosers {len(losers)}: ' + ', '.join(f'{k} {v}' for k, v in losers['class'].value_counts().items()))
    print(f'losers with stop at the liquidity: {losers.stop_at_liquidity.sum()}/{len(losers)}; '
          f'winners: {d[d.status == "closed_tp"].stop_at_liquidity.sum()}/{(d.status == "closed_tp").sum()}')
    print(f'losers that reached +0.5R first: {(losers.mfe_r >= 0.5).sum()}/{len(losers)}')


# ---------------------------------------------------------------------------
# Backtest test of refinements (rules fixed before running):
#   baseline     live Order Block Retest, protection ON (as live now)
#   no_protect   same, protection OFF (what gold traded with before 2026-12-16)
#   skip_liq     skip trades whose stop sits 0..0.6 ATR beyond the nearest swing
#   past_liq     for those trades, move the stop to the swing + 1.0 ATR(56) past it
#                (target = 2x the new risk, same money at risk)
# On HFM 1H (scripts/import_mt5_history.py), live gates and expiry, costs =
# entry-candle spread + $0.10. Primary test 2023-2024 (none of these ideas
# came from it); 2025-2026 reported separately.

def _pivot_levels(df: pd.DataFrame, idx: int, long: bool) -> list:
    lo = max(0, idx - SWING_LOOKBACK)
    col = 'low' if long else 'high'
    vals = df[col].to_numpy()[lo:idx + 1]
    out = []
    for i in range(SWING_BARS, len(vals) - SWING_BARS):  # confirmed: SWING_BARS candles after it
        window = vals[i - SWING_BARS:i + SWING_BARS + 1]
        if (long and vals[i] == window.min()) or (not long and vals[i] == window.max()):
            out.append(vals[i])
    return out


def liquidity_swing(df, idx, signal, a):
    """The nearest swing past entry on the stop side, if the stop sits
    0..STOP_NEAR_SWING_ATR ATR beyond it; else None."""
    from backtesting.engine import TradeDirection
    long = signal.direction == TradeDirection.LONG
    sign = 1 if long else -1
    swings = [s for s in _pivot_levels(df, idx, long) if (s < signal.entry_price if long else s > signal.entry_price)]
    if not swings or not a:
        return None
    nearest = max(swings) if long else min(swings)
    gap = sign * (nearest - signal.stop_loss) / a
    return nearest if 0 <= gap <= STOP_NEAR_SWING_ATR else None


def backtest():
    import contextlib, io
    sys.path.insert(0, str(ENGINE / 'scripts'))
    import filter_tests as ft
    from backtesting.engine import Signal, TradeDirection, TradeStatus
    from backtesting.live_parity import PRODUCTION_MIN_CONFIDENCE, live_gated_strategy_func, run_on_window
    from trading.protection import ProtectionRule

    _, tuned = ft.load('XAUUSD')
    df = load('1h')
    a = atr(df, ATR_PERIOD).to_numpy()
    variants = {'baseline': (True, None), 'no_protect': (False, None),
                'skip_liq': (True, 'skip'), 'past_liq': (True, 'move')}
    rows = []
    for name, (protect, change) in variants.items():
        strategy, warmup = ft.build('XAUUSD', tuned, {})
        gated = live_gated_strategy_func(strategy, min_confidence=PRODUCTION_MIN_CONFIDENCE)

        def func(frame, idx, change=change):
            s = gated(frame, idx)
            if s is None or change is None:
                return s
            swing = liquidity_swing(frame, idx, s, a[idx] if idx < len(a) else None)
            if swing is None:
                return s
            if change == 'skip':
                return None
            sign = 1 if s.direction == TradeDirection.LONG else -1
            stop = swing - sign * 1.0 * a[idx]
            risk = abs(s.entry_price - stop)
            return Signal(time=s.time, direction=s.direction, entry_price=s.entry_price, stop_loss=stop,
                          take_profit=s.entry_price + sign * 2 * risk, signal_name=s.signal_name,
                          confidence=s.confidence, notes=s.notes)

        with contextlib.redirect_stdout(io.StringIO()):
            res = run_on_window(df, df.index[warmup], func, warmup=warmup, expiry_hours=tuned['expiry_hours'],
                                protection=ProtectionRule() if protect else ProtectionRule.OFF)
        for t in res.trades:
            if t.status not in (TradeStatus.CLOSED_TP, TradeStatus.CLOSED_SL):
                continue
            cost = df.loc[t.entry_time, 'spread'] * 0.01 + 0.10
            rows.append({'variant': name, 'entry': t.entry_time,
                         'r': t.r_multiple - cost / abs(t.entry_price - t.stop_loss)})
    d = pd.DataFrame(rows)

    def line(x):
        v = x.sort_values('entry').r.to_numpy()
        if not len(v):
            return 'n=0'
        rng = np.random.default_rng(1)
        lo, hi = np.percentile(v[rng.integers(0, len(v), (4000, len(v)))].mean(1), [2.5, 97.5])
        eq = np.cumsum(v * 0.5)
        dd = (np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:] - eq).max()
        return (f'n={len(v):>3} WR {(v > 0).mean():4.0%} {v.mean():+.3f}R/t (95% {lo:+.2f}..{hi:+.2f}) '
                f'total {eq[-1]:+5.1f}% maxDD {dd:4.1f}%')
    for period, (a0, b0) in {'2023-2024 (primary)': ('2023-01-01', '2025-01-01'),
                             '2025-2026': ('2025-01-01', '2027-01-01')}.items():
        print(f'\n===== {period}  (0.5% risk)')
        for name in variants:
            x = d[(d.variant == name) & (d.entry >= a0) & (d.entry < b0)]
            print(f'  {name:11s} {line(x)}')


if __name__ == '__main__' and len(sys.argv) > 1 and sys.argv[1] == 'backtest':
    backtest()
