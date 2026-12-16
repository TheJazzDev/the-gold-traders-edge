"""
Read MT5's own history files (Bases/<server>/history/<symbol>/<year>.hcc).

Layout, worked out from the files themselves: a text header with the symbol
at 0xa4, an index of 18-byte day entries at 0xe4, then one block per day: a
129-byte header, the daily candle, and the day's M1 candles. Every candle is
MT5's 60-byte MqlRates record. Times are broker server time.
"""
import struct
from pathlib import Path

import numpy as np
import pandas as pd

SYMBOL_AT, INDEX_AT, BLOCK_HEADER = 0xa4, 0xe4, 129
DAY = struct.Struct('<HHIIHI')  # day number, M1 count, updated, checksum, complete, offset
RATES = np.dtype([('time', '<i8'), ('open', '<f8'), ('high', '<f8'), ('low', '<f8'), ('close', '<f8'),
                  ('tick_volume', '<i8'), ('spread', '<i4'), ('real_volume', '<i8')])
COLUMNS = ['open', 'high', 'low', 'close', 'tick_volume', 'spread']


def _days(raw: bytes):
    """(M1 count, offset) of each finished day. The day still forming when
    the terminal last ran has no count and is left out."""
    at = INDEX_AT
    while at + DAY.size <= len(raw):
        _, count, _, _, complete, offset = DAY.unpack_from(raw, at)
        if offset == 0 or at >= offset:
            return
        if complete and count:
            yield count, offset
        at += DAY.size


def read_hcc(path, symbol: str = 'XAUUSD', point: float = 0.01) -> pd.DataFrame:
    """M1 candles in server time; spread in price units."""
    raw = Path(path).read_bytes()
    found = raw[SYMBOL_AT:SYMBOL_AT + 64].decode('utf-16-le', 'replace').split('\0')[0]
    if found != symbol:
        raise ValueError(f'{path}: expected {symbol}, found {found!r}')
    parts = []
    for count, offset in _days(raw):
        start = offset + BLOCK_HEADER + RATES.itemsize  # skip the daily candle
        if start + count * RATES.itemsize > len(raw):
            raise ValueError(f'{path}: truncated')
        parts.append(np.frombuffer(raw, RATES, count, start))
    if not parts:
        raise ValueError(f'{path}: no candles')
    rates = np.concatenate(parts)
    df = pd.DataFrame({c: rates[c] for c in COLUMNS}, index=pd.to_datetime(rates['time'], unit='s'))
    df['spread'] = df['spread'] * point
    return df.sort_index()
