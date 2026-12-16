#!/usr/bin/env python3
"""
Turn the broker's 1-minute history exported by scripts/mt5/ExportHistory.mq5
into M15 and 1H candles for the research scripts, with the broker's spread.

The export subtracted GMT+2/+3 by the US summer-time calendar, but HFM's
server clock is Europe/Athens time (it follows European summer time). So
exported_to_utc() undoes the export's shift and converts properly. The
result is then checked, per clock season, against Dukascopy's UTC 1H closes
for the same pair: the best-fitting extra shift is applied and printed (it
should be 0 h).

Writes data/processed/<pair>_15m_mt5.csv and <pair>_1h_mt5.csv:
open, high, low, close, volume (tick volume), spread (median, points).

Run from packages/engine:
    venv/bin/python scripts/import_mt5_history.py [--pairs EURUSD,GBPUSD]
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
EXPORT = (Path.home() / 'Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/users'
          / Path.home().name / 'AppData/Roaming/MetaQuotes/Terminal/Common/Files/gte_export')
OUT = ENGINE / 'data' / 'processed'


def _us_summer(ts: pd.Series) -> pd.Series:
    """The export's rule: second Sunday of March to first Sunday of November."""
    years = ts.dt.year
    mar = pd.to_datetime(years.astype(str) + '-03-01')
    nov = pd.to_datetime(years.astype(str) + '-11-01')
    start = mar + pd.to_timedelta((6 - mar.dt.dayofweek) % 7 + 7, unit='D')
    end = nov + pd.to_timedelta((6 - nov.dt.dayofweek) % 7, unit='D')
    return (ts >= start) & (ts < end)


def exported_to_utc(epoch: pd.Series) -> pd.Series:
    """UTC timestamps for the export's `time` column."""
    stamped = pd.to_datetime(epoch, unit='s')
    approx_server = stamped + pd.Timedelta(hours=2)
    server = stamped + pd.to_timedelta(np.where(_us_summer(approx_server), 3, 2), unit='h')
    local = server.dt.tz_localize('Europe/Athens', ambiguous='NaT', nonexistent='NaT')
    return local.dt.tz_convert('UTC').dt.tz_localize(None)


def to_epoch(ts: pd.Series) -> pd.Series:
    """UTC timestamps -> epoch seconds, whatever the datetime resolution."""
    return (ts - pd.Timestamp('1970-01-01')) // pd.Timedelta(seconds=1)


def best_shift_hours(broker_close: pd.Series, reference_close: pd.Series, max_hours: int = 4) -> int:
    """Hours to ADD to the broker's timestamps so its hourly closes line up
    with the UTC reference (smallest median absolute difference)."""
    best, best_err = 0, np.inf
    for h in range(-max_hours, max_hours + 1):
        moved = pd.Series(broker_close.to_numpy(), index=broker_close.index + pd.Timedelta(hours=h))
        joined = pd.concat([moved, reference_close], axis=1, join='inner').dropna()
        if len(joined) < 50:
            continue
        err = (joined.iloc[:, 0] - joined.iloc[:, 1]).abs().median()
        if err < best_err:
            best, best_err = h, err
    return best


def to_bars(raw: pd.DataFrame, shift_hours: int, rule: str) -> pd.DataFrame:
    """`raw['time']` is UTC epoch seconds."""
    df = raw.copy()
    df.index = pd.to_datetime(df['time'], unit='s') + pd.Timedelta(hours=shift_hours)
    df = df.rename(columns={'tick_volume': 'volume'})
    out = df.resample(rule, label='left', closed='left').agg(
        {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum', 'spread': 'median'})
    return out.dropna(subset=['open'])


def season(index: pd.DatetimeIndex) -> np.ndarray:
    """'summer' between the European clock changes (last Sunday of March and of October), else 'winter'."""
    months = index.month
    return np.where((months > 3) & (months < 11), 'summer', 'winter')


def save(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    out.index = out.index.tz_localize('UTC')
    out.index.name = 'Datetime'
    out.to_csv(path)


def import_pair(pair: str) -> None:
    raw = pd.read_csv(EXPORT / f'{pair}_m1.csv')
    utc = exported_to_utc(raw['time'])
    raw = raw[utc.notna().to_numpy()].assign(time=to_epoch(utc.dropna()).to_numpy())
    hourly = to_bars(raw, 0, '1h')
    ref_path = OUT / f'{pair.lower()}_1h_dukascopy.csv'
    shifts = {'summer': 0, 'winter': 0}
    if ref_path.exists():
        ref = pd.read_csv(ref_path, index_col=0, parse_dates=True)['close']
        ref.index = ref.index.tz_localize(None) if ref.index.tz is not None else ref.index
        for name in shifts:
            part = hourly['close'][season(hourly.index) == name]
            shifts[name] = best_shift_hours(part, ref)
    else:
        print(f'{pair}: no Dukascopy reference, clock not checked')

    raw_index = pd.to_datetime(raw['time'], unit='s')
    raw_season = season(pd.DatetimeIndex(raw_index))
    frames = []
    for name, h in shifts.items():
        frames.append(raw[raw_season == name].assign(time=lambda d, h=h: d['time'] + h * 3600))
    fixed = pd.concat(frames).sort_values('time')

    m15, h1 = to_bars(fixed, 0, '15min'), to_bars(fixed, 0, '1h')
    save(m15, OUT / f'{pair.lower()}_15m_mt5.csv')
    save(h1, OUT / f'{pair.lower()}_1h_mt5.csv')
    print(f'{pair}: clock fix summer {shifts["summer"]:+d} h, winter {shifts["winter"]:+d} h; '
          f'{len(m15)} M15 bars {m15.index[0]} .. {m15.index[-1]}; '
          f'median spread {m15["spread"].median():.0f} points')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pairs', default=None, help='default: every exported file')
    args = parser.parse_args()
    pairs = ([p.strip().upper() for p in args.pairs.split(',')] if args.pairs
             else sorted(f.name.split('_')[0] for f in EXPORT.glob('*_m1.csv')))
    for pair in pairs:
        import_pair(pair)


if __name__ == '__main__':
    main()
