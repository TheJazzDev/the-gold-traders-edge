import numpy as np
import pandas as pd
import pytest

from research.scalping.indicators import Bars, Market, fib_level, swing_points
from research.scalping.levels import build_levels, day_range_levels
from tests.research.helpers import random_walk


@pytest.fixture(scope='module')
def frame():
    return random_walk()


def test_there_are_22_candidates_and_each_one_is_active_sometimes(frame):
    levels = build_levels(Market.from_frame(frame))
    assert len(levels) == 22
    assert all(np.isfinite(c.level).any() for c in levels.values())


@pytest.mark.parametrize('cut', [12003, 15001, 17777])
def test_nothing_uses_a_candle_that_has_not_closed(frame, cut):
    whole, part = Market.from_frame(frame), Market.from_frame(frame.iloc[:cut])
    np.testing.assert_allclose(whole.unit[:cut], part.unit)
    np.testing.assert_array_equal(whole.trend[:cut], part.trend)
    a, b = build_levels(whole), build_levels(part)
    for name in a:
        np.testing.assert_allclose(a[name].level[:cut], b[name].level, err_msg=name)


def test_the_candle_itself_cannot_change_its_own_level(frame):
    changed = frame.copy()
    changed.iloc[-1, :4] = [3000, 3100, 2900, 3050]
    a, b = build_levels(Market.from_frame(frame)), build_levels(Market.from_frame(changed))
    for name in a:
        np.testing.assert_allclose(a[name].level[-1], b[name].level[-1], err_msg=name)


def test_a_swing_is_known_only_after_five_more_candles():
    high = np.array([1, 2, 3, 4, 5, 9, 5, 4, 3, 2, 1, 1.0])
    positions, known_at = swing_points(high)
    assert positions.tolist() == [5] and known_at.tolist() == [10]


def test_fib_levels():
    assert fib_level(100.0, 110.0, 0.5, side=1) == 105
    assert fib_level(100.0, 110.0, 0.382, side=1) == pytest.approx(106.18)
    assert fib_level(100.0, 110.0, 0.382, side=-1) == pytest.approx(103.82)


def test_previous_day_runs_from_18_00_new_york():
    frame = random_walk(6000, start='2024-01-08 00:00')
    frame.loc['2024-01-09 22:30', 'high'] = 2500  # 17:30 New York, still the 9th
    frame.loc['2024-01-09 23:30', 'high'] = 2600  # 18:30 New York, already the 10th
    high, _ = day_range_levels(Market.from_frame(frame))
    at = frame.index.get_loc
    assert high[at(pd.Timestamp('2024-01-10 12:00'))] == 2500
    assert high[at(pd.Timestamp('2024-01-11 12:00'))] == 2600


def test_bars_are_only_seen_once_closed():
    frame = random_walk(30)
    market = Market.from_frame(frame, allow_short=True)
    bars = Bars.build(market, 5)
    seen = bars.as_of(bars.close, market.time)
    assert np.isnan(seen[4]) and seen[5] == frame['close'].iloc[4] and seen[9] == frame['close'].iloc[4]
