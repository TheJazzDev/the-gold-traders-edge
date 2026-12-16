"""Liquidity sweep detector for the gold sweep-entry test."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

from gold_sweep_test import sweep_at  # noqa: E402


def bars(highs, lows, closes):
    return np.array(highs, float), np.array(lows, float), np.array(closes, float)


def test_short_sweep_takes_a_swing_high_and_closes_back_below():
    # swing high 110 at index 3 (3 lower highs each side), then index 8 pokes 111 and closes 108
    highs = [100, 101, 102, 110, 103, 102, 101, 104, 111]
    lows = [95] * 9
    closes = [99, 100, 101, 105, 101, 100, 100, 103, 108]
    h, l, c = bars(highs, lows, closes)
    assert sweep_at(h, l, c, 8, lookback=48, swing_bars=3) == ('SHORT', 110.0)


def test_close_above_the_swing_is_a_breakout_not_a_sweep():
    highs = [100, 101, 102, 110, 103, 102, 101, 104, 112]
    closes = [99, 100, 101, 105, 101, 100, 100, 103, 111]
    h, l, c = bars(highs, [95] * 9, closes)
    assert sweep_at(h, l, c, 8, lookback=48, swing_bars=3) is None


def test_swing_already_taken_out_earlier_does_not_count():
    highs = [100, 101, 102, 110, 103, 102, 101, 110.5, 111]
    closes = [99, 100, 101, 105, 101, 100, 100, 103, 108]
    h, l, c = bars(highs, [95] * 9, closes)
    assert sweep_at(h, l, c, 8, lookback=48, swing_bars=3) is None


def test_long_sweep_mirror():
    lows = [100, 99, 98, 90, 97, 98, 99, 96, 89]
    closes = [101, 100, 99, 95, 99, 100, 100, 97, 92]
    h, l, c = bars([105] * 9, lows, closes)
    assert sweep_at(h, l, c, 8, lookback=48, swing_bars=3) == ('LONG', 90.0)
