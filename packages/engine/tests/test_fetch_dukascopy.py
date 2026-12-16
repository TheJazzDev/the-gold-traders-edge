"""Tests for the Dukascopy minute-history parser."""
import lzma
import struct
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

from fetch_dukascopy import parse_day, resample, scale_for, url_for  # noqa: E402


def pack(records):
    # Dukascopy minute record: seconds from midnight, open, close, low, high, volume
    return lzma.compress(b''.join(struct.pack('>IIIIIf', *r) for r in records))


def test_parse_day_record_order():
    raw = pack([(0, 113527, 113550, 113524, 113553, 251.0), (60, 113551, 113575, 113551, 113579, 223.5)])
    df = parse_day(raw, date(2025, 6, 2), 1e5)
    assert list(df.index) == [pd.Timestamp('2025-06-02 00:00'), pd.Timestamp('2025-06-02 00:01')]
    first = df.iloc[0]
    assert (first.open, first.high, first.low, first.close) == pytest.approx((1.13527, 1.13553, 1.13524, 1.13550))
    assert first.volume == pytest.approx(251.0)


def test_parse_day_jpy_scale():
    df = parse_day(pack([(0, 150123, 150200, 150100, 150250, 1.0)]), date(2025, 6, 2), scale_for('USDJPY'))
    assert df.iloc[0].open == pytest.approx(150.123)
    assert scale_for('EURUSD') == 1e5


def test_parse_day_empty_file_is_empty_frame():
    assert parse_day(b'', date(2025, 6, 7), 1e5).empty


def test_url_month_is_zero_based():
    assert url_for('EURUSD', date(2025, 6, 2)).endswith('/EURUSD/2025/05/02/BID_candles_min_1.bi5')


def test_resample_15m_ohlc():
    idx = pd.date_range('2025-06-02 00:00', periods=30, freq='1min')
    df = pd.DataFrame({'open': range(30), 'high': [x + 0.5 for x in range(30)],
                       'low': [x - 0.5 for x in range(30)], 'close': [x + 0.1 for x in range(30)],
                       'volume': 1.0}, index=idx)
    out = resample(df, '15min')
    assert len(out) == 2
    assert out.iloc[0].open == 0 and out.iloc[0].close == pytest.approx(14.1)
    assert out.iloc[0].high == pytest.approx(14.5) and out.iloc[0].low == pytest.approx(-0.5)
    assert out.iloc[0].volume == 15


def test_hourly_url_is_one_file_per_month():
    from fetch_dukascopy import hourly_url_for
    assert hourly_url_for('EURGBP', date(2025, 6, 1)).endswith('/EURGBP/2025/05/BID_candles_hour_1.bi5')


def test_parse_month_offsets_from_month_start():
    from fetch_dukascopy import parse_month
    raw = pack([(0, 85000, 85010, 84990, 85020, 1.0), (3600 * 25, 85100, 85110, 85090, 85120, 1.0)])
    df = parse_month(raw, date(2025, 6, 1), 1e5)
    assert list(df.index) == [pd.Timestamp('2025-06-01 00:00'), pd.Timestamp('2025-06-02 01:00')]
    assert df.iloc[1].high == pytest.approx(0.8512)


def test_flat_zero_volume_candles_are_dropped():
    # Dukascopy fills weekends and holidays with flat, zero-volume candles
    from fetch_dukascopy import drop_closed_market
    idx = pd.date_range('2025-06-06 21:00', periods=3, freq='1h')
    df = pd.DataFrame({'open': [1.1, 1.2, 1.2], 'high': [1.2, 1.2, 1.2], 'low': [1.0, 1.2, 1.2],
                       'close': [1.2, 1.2, 1.2], 'volume': [5.0, 0.0, 0.0]}, index=idx)
    assert list(drop_closed_market(df).index) == [idx[0]]
