#!/usr/bin/env python3
"""
Download Dukascopy's free 1-minute BID history and save M15 and 1H candles.

Yahoo only gives ~2 years of hourly history and 60 days of 15-minute bars,
too little to judge exits on 15-minute candles or to screen new pairs.
Dukascopy publishes one LZMA file per pair per day:
    https://datafeed.dukascopy.com/datafeed/{PAIR}/{YYYY}/{MM0}/{DD}/BID_candles_min_1.bi5
(month is 0-based). Each record is 24 bytes, big-endian `>IIIIIf`:
seconds from midnight UTC, open, close, low, high, volume. Prices are
integers over 1e5 (1e3 for JPY pairs). Weekend days are empty files.

Raw files are cached under data/raw/dukascopy/ so reruns don't download
again. The site is slow to accept a new connection (~20 s, and IPv6 hangs)
but fast after that, so each worker keeps one IPv4 keep-alive session.

Usage (from packages/engine):
    venv/bin/python scripts/fetch_dukascopy.py --pairs EURUSD,GBPUSD --start 2023-01-01 --end 2026-12-15
Writes data/processed/<pair>_15m_dukascopy.csv and <pair>_1h_dukascopy.csv.
With --hourly, only <pair>_1h_dukascopy.csv, from one file per month
(BID_candles_hour_1.bi5, offsets from the 1st of the month).
"""
import argparse
import lzma
import socket
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

ENGINE = Path(__file__).resolve().parent.parent
RAW = ENGINE / 'data' / 'raw' / 'dukascopy'
OUT = ENGINE / 'data' / 'processed'
BASE_URL = 'https://datafeed.dukascopy.com/datafeed'
RECORD = struct.Struct('>IIIIIf')
WORKERS = 1
PAUSE = 3.0  # seconds between requests: ~200 quick ones trip a 429 that lasts ~45 min
RETRIES = 15


def scale_for(pair: str) -> float:
    return 1e3 if pair.endswith('JPY') else 1e5


def url_for(pair: str, day: date) -> str:
    return f'{BASE_URL}/{pair}/{day.year}/{day.month - 1:02d}/{day.day:02d}/BID_candles_min_1.bi5'


def hourly_url_for(pair: str, month: date) -> str:
    """One file of hourly candles per month (far fewer requests than minutes)."""
    return f'{BASE_URL}/{pair}/{month.year}/{month.month - 1:02d}/BID_candles_hour_1.bi5'


def parse_day(raw: bytes, day: date, scale: float) -> pd.DataFrame:
    """One day's minute candles, UTC-naive index."""
    return _parse(raw, datetime(day.year, day.month, day.day), scale)


def parse_month(raw: bytes, month: date, scale: float) -> pd.DataFrame:
    """One month's hourly candles; offsets count from the 1st, 00:00 UTC."""
    return _parse(raw, datetime(month.year, month.month, 1), scale)


def _parse(raw: bytes, midnight: datetime, scale: float) -> pd.DataFrame:
    columns = ['open', 'high', 'low', 'close', 'volume']
    if not raw:
        return pd.DataFrame(columns=columns, dtype=float)
    data = lzma.decompress(raw)
    rows, index = [], []
    for secs, o, c, lo, hi, vol in RECORD.iter_unpack(data):
        index.append(midnight + timedelta(seconds=secs))
        rows.append((o / scale, hi / scale, lo / scale, c / scale, vol))
    return pd.DataFrame(rows, columns=columns, index=pd.DatetimeIndex(index))


def drop_closed_market(df: pd.DataFrame) -> pd.DataFrame:
    """Dukascopy fills weekends and holidays with flat, zero-volume candles;
    a strategy must not see them as real quiet trading."""
    flat = (df['volume'] == 0) & (df['high'] == df['low'])
    return df[~flat]


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    out = drop_closed_market(df).resample(rule, label='left', closed='left').agg(
        {'open': 'first', 'high': 'max', 'low': 'min', 'close': 'last', 'volume': 'sum'})
    return out.dropna(subset=['open'])


_local = threading.local()


def _session():
    if not hasattr(_local, 'session'):
        import requests
        import urllib3.util.connection as conn
        conn.allowed_gai_family = lambda: socket.AF_INET  # IPv6 connects hang
        _local.session = requests.Session()
    return _local.session


def fetch_raw(pair: str, day: date) -> bytes:
    return _fetch(url_for(pair, day), RAW / pair / f'{day.isoformat()}.bi5', f'{pair} {day}')


def _fetch(url: str, cached: Path, label: str) -> bytes:
    if cached.exists():
        return cached.read_bytes()
    last_error = None
    for attempt in range(RETRIES):
        try:
            time.sleep(PAUSE)  # stay under the rate limit
            response = _session().get(url, timeout=60)
            if response.status_code == 429:  # rate limited: back off, keep the session
                last_error = "429 Too Many Requests"
                time.sleep(300)  # the block lasts tens of minutes
                continue
            if response.status_code == 404:
                content = b''
            else:
                response.raise_for_status()
                content = response.content
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(content)
            return content
        except Exception as error:  # network hiccup: retry with a fresh session
            last_error = error
            _local.__dict__.pop('session', None)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f'{label}: {last_error}')


def fetch_pair(pair: str, start: date, end: date) -> pd.DataFrame:
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    scale = scale_for(pair)
    with ThreadPoolExecutor(WORKERS) as pool:
        raws = list(pool.map(lambda d: fetch_raw(pair, d), days))
    frames = [parse_day(raw, day, scale) for raw, day in zip(raws, days) if raw]
    return pd.concat(frames).sort_index()


def fetch_pair_hourly(pair: str, start: date, end: date) -> pd.DataFrame:
    months, m = [], date(start.year, start.month, 1)
    while m <= end:
        months.append(m)
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    scale = scale_for(pair)
    frames = []
    for month in months:  # one at a time: these are few, and the site rate-limits
        raw = _fetch(hourly_url_for(pair, month), RAW / pair / f'{month:%Y-%m}_hour.bi5', f'{pair} {month:%Y-%m}')
        if raw:
            frames.append(parse_month(raw, month, scale))
    return pd.concat(frames).sort_index()


def save(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    out.index = out.index.tz_localize('UTC')
    out.index.name = 'Datetime'
    out.to_csv(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--pairs', required=True)
    parser.add_argument('--start', required=True)
    parser.add_argument('--end', required=True)
    parser.add_argument('--hourly', action='store_true',
                        help='only 1H candles, from monthly files (for screening many pairs)')
    args = parser.parse_args()
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    for pair in [p.strip().upper() for p in args.pairs.split(',') if p.strip()]:
        t0 = time.time()
        if args.hourly:
            hours = fetch_pair_hourly(pair, start, end)
            save(drop_closed_market(hours), OUT / f'{pair.lower()}_1h_dukascopy.csv')
            print(f'{pair}: {len(hours)} hours {hours.index[0]} .. {hours.index[-1]} '
                  f'({time.time() - t0:.0f}s)', flush=True)
            continue
        minutes = fetch_pair(pair, start, end)
        low = pair.lower()
        save(resample(minutes, '15min'), OUT / f'{low}_15m_dukascopy.csv')
        save(resample(minutes, '1h'), OUT / f'{low}_1h_dukascopy.csv')
        print(f'{pair}: {len(minutes)} minutes {minutes.index[0]} .. {minutes.index[-1]} '
              f'({time.time() - t0:.0f}s)', flush=True)


if __name__ == '__main__':
    sys.exit(main())
