import struct

import pandas as pd
import pytest

from research.scalping.clock import server_to_utc
from research.scalping.hcc import read_hcc
from research.scalping.history import drop_sealed, quality

BAR = struct.Struct('<q4dqiq')
FIRST = int(pd.Timestamp('2024-01-02 01:02').timestamp())


def bar(i):
    return BAR.pack(FIRST + 60 * i, 2000 + i, 2001 + i, 1999 + i, 2000.5 + i, 10, 25, 0)


def write_file(path, bars=3, symbol='XAUUSD'):
    head = bytearray(0xe4)
    head[0xa4:0xa4 + 2 * len(symbol)] = symbol.encode('utf-16-le')
    offset = 0xe4 + 18 * 4
    index = struct.pack('<HHIIHI', 27682, bars, 0, 0, 1, offset).ljust(18 * 4, b'\0')
    path.write_bytes(bytes(head) + index + bytes(129) + bar(0) + b''.join(bar(i) for i in range(bars)))
    return path


def test_reads_every_minute_and_leaves_out_the_daily_candle(tmp_path):
    df = read_hcc(write_file(tmp_path / '2024.hcc'))
    assert len(df) == 3
    assert df.index[0] == pd.Timestamp('2024-01-02 01:02')
    assert df.iloc[1][['open', 'high', 'low', 'close', 'tick_volume']].tolist() == [2001, 2002, 2000, 2001.5, 10]
    assert df['spread'].iloc[0] == pytest.approx(0.25)


def test_truncated_file_is_an_error(tmp_path):
    path = write_file(tmp_path / '2024.hcc')
    path.write_bytes(path.read_bytes()[:-30])
    with pytest.raises(ValueError, match='truncated'):
        read_hcc(path)


def test_other_files_are_an_error(tmp_path):
    with pytest.raises(ValueError, match='EURUSD'):
        read_hcc(write_file(tmp_path / '2024.hcc', symbol='EURUSD'))


@pytest.mark.parametrize('source, server, utc', [
    ('fundednext', '2024-01-10 01:00', '2024-01-09 23:00'),
    ('fundednext', '2024-07-10 01:00', '2024-07-09 22:00'),
    ('fundednext', '2024-03-20 01:00', '2024-03-19 22:00'),  # US on summer time, Europe not yet
    ('hfm', '2024-01-10 01:00', '2024-01-09 23:00'),
    ('hfm', '2024-07-10 01:00', '2024-07-09 22:00'),
    ('hfm', '2024-03-20 00:00', '2024-03-19 22:00'),  # the same market open, an hour earlier on HFM's clock
])
def test_each_broker_changes_its_clock_on_its_own_dates(source, server, utc):
    assert server_to_utc(pd.DatetimeIndex([server]), source)[0] == pd.Timestamp(utc)


def test_sealed_rows_need_an_explicit_unseal():
    df = pd.DataFrame({'close': [1, 2]}, index=pd.to_datetime(['2024-12-31 20:00', '2025-01-01 00:00']))
    assert len(drop_sealed(df, unseal=False)) == 1
    assert len(drop_sealed(df, unseal=True)) == 2


def test_quality_counts_gaps_and_outliers():
    idx = pd.to_datetime(['2024-01-10 10:00', '2024-01-10 10:01', '2024-01-10 10:20'])
    df = pd.DataFrame({'open': 2000.0, 'high': 2001.0, 'low': 1999.0, 'close': [2000.0, 2000.0, 2100.0],
                       'spread': 0.25}, index=idx)
    row = quality(df).iloc[0]
    assert (row['candles'], row['gaps'], row['outliers']) == (3, 1, 1)
