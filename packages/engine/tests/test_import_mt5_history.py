"""MT5 history import: the clock offset is measured against a UTC reference."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

from import_mt5_history import best_shift_hours, to_bars  # noqa: E402


def test_best_shift_finds_a_two_hour_offset():
    idx = pd.date_range('2025-01-06', periods=500, freq='1h')
    rng = np.random.default_rng(1)
    ref = pd.Series(1.1 + np.cumsum(rng.normal(0, 0.001, len(idx))), index=idx)
    shifted = pd.Series(ref.to_numpy(), index=idx + pd.Timedelta(hours=2))  # broker clock 2 h ahead
    assert best_shift_hours(shifted, ref) == -2


def test_to_bars_keeps_spread():
    t = pd.Timestamp('2025-06-02 08:00')
    raw = pd.DataFrame({'time': [int(t.timestamp()) + 60 * i for i in range(30)],
                        'open': 1.0, 'high': 1.1, 'low': 0.9, 'close': 1.0,
                        'tick_volume': 1, 'spread': [10] * 15 + [20] * 15})
    bars = to_bars(raw, shift_hours=0, rule='15min')
    assert list(bars['spread']) == [10, 20]
    assert bars.index[0] == t


def test_server_time_follows_european_summer_time():
    from import_mt5_history import exported_to_utc
    # 2025-03-17 12:00 server time: US already on summer time, Europe not yet,
    # so HFM is UTC+2. The export subtracted 3 h (US rule) -> stamped 09:00.
    exported = int(pd.Timestamp('2025-03-17 09:00').timestamp())
    assert exported_to_utc(pd.Series([exported]))[0] == pd.Timestamp('2025-03-17 10:00')
    # mid-summer both agree: server 12:00 = UTC 09:00, export stamped 09:00
    summer = int(pd.Timestamp('2025-07-01 09:00').timestamp())
    assert exported_to_utc(pd.Series([summer]))[0] == pd.Timestamp('2025-07-01 09:00')


def test_epoch_round_trip_keeps_the_date():
    from import_mt5_history import exported_to_utc, to_epoch
    exported = pd.Series([int(pd.Timestamp('2025-07-01 09:00').timestamp())])
    assert to_epoch(exported_to_utc(exported)).iloc[0] == exported.iloc[0]
