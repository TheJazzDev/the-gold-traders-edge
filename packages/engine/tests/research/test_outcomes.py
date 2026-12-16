import numpy as np
import pandas as pd
import pytest

from research.scalping.costs import net
from research.scalping.entries import find_entries
from research.scalping.indicators import Market
from research.scalping.levels import Candidate
from research.scalping.outcomes import score
from tests.research.helpers import candles

FLAT = (105, 105.2, 104.8, 105)
DIP = (102, 102.1, 99.9, 99.95)      # touches 100
RECLAIM = (99.95, 101, 99.9, 100.8)  # closes up, back above 100


def market(rows, side=1, unit=1.0, spread=0.25):
    m = Market.from_frame(candles(rows, spread=spread), allow_short=True)
    m.unit, m.trend = np.full(len(m), unit), np.full(len(m), side)
    return m


def at_100(m, kind='level'):
    return Candidate('test', kind, np.full(len(m), 100.0))


def flip(rows):
    return [(200 - o, 200 - l, 200 - h, 200 - c) for o, h, l, c in rows]


@pytest.mark.parametrize('side', [1, -1])
def test_touch_then_reclaim_enters_at_the_next_open(side):
    rows = [FLAT, DIP, RECLAIM, FLAT]
    m = market(rows if side == 1 else flip(rows), side)
    assert find_entries(m, at_100(m)).tolist() == [3]


def test_no_second_entry_until_price_has_moved_a_unit_away():
    near = (100.8, 100.9, 100.05, 100.5)
    again = (100.2, 100.6, 100.0, 100.5)
    m = market([FLAT, DIP, RECLAIM, near, again, again, FLAT, DIP, RECLAIM, FLAT])
    assert find_entries(m, at_100(m)).tolist() == [3, 9]


def test_poking_up_through_a_level_and_slipping_back_is_not_a_pullback():
    below = (99, 99.2, 98.8, 99)
    poke = (99, 100.4, 99, 100.3)
    m = market([FLAT, DIP] + [below] * 6 + [poke, DIP, RECLAIM, FLAT])
    assert find_entries(m, at_100(m)).tolist() == []


def test_a_level_that_only_just_became_the_nearest_is_not_a_pullback():
    # the $100 step becomes "nearest below" the moment price pokes above it
    below, poke = (97, 97.2, 96.8, 97), (97, 100.4, 97, 100.3)
    m = market([below, below, poke, DIP, RECLAIM, FLAT])
    level = np.array([90, 90, 90, 100, 100, 100.0])
    assert find_entries(m, Candidate('step', 'level', level)).tolist() == []


def test_a_reclaim_after_five_minutes_is_too_late():
    under = (99.95, 99.97, 99.8, 99.9)
    m = market([FLAT, DIP, under, under, under, under, RECLAIM, FLAT])
    assert find_entries(m, at_100(m)).tolist() == []


def test_no_entry_when_the_trend_has_gone():
    m = market([FLAT, DIP, RECLAIM, FLAT])
    m.trend[2:] = 0
    assert find_entries(m, at_100(m)).tolist() == []


def test_a_stop_hunt_has_to_break_the_level():
    tap = (102, 102.1, 100.0, 100.02)
    m = market([FLAT, tap, (100.02, 101, 100.01, 100.8), FLAT])
    assert find_entries(m, at_100(m)).tolist() == [3]
    assert find_entries(m, at_100(m, 'sweep')).tolist() == []
    m = market([FLAT, DIP, RECLAIM, FLAT])
    assert find_entries(m, at_100(m, 'sweep')).tolist() == [3]


def test_one_entry_per_open_window():
    up = [(100 + i, 101.5 + i, 99.9 + i, 101.4 + i) for i in range(6)]
    m = market(up)
    window = Candidate('open', 'open', np.array([np.nan, 1, 1, 1, 1, np.nan]))
    assert find_entries(m, window).tolist() == [2]


def test_win_loss_and_both_in_one_candle():
    entry = (100, 100.1, 99.9, 100)
    win = score(market([entry, (100, 100.7, 100, 100.6)]), np.array([0])).iloc[0]
    assert (win['result'], win['minutes']) == ('win', 2) and win['gross'] == pytest.approx(0.6)
    loss = score(market([entry, (100, 100, 99.3, 99.5)]), np.array([0])).iloc[0]
    assert loss['result'] == 'loss' and loss['gross'] == pytest.approx(-0.6)
    both = score(market([(100, 100.7, 99.3, 100)]), np.array([0])).iloc[0]
    assert both['result'] == 'loss' and both['both_hit']


def test_a_gap_through_the_stop_fills_at_the_open():
    row = score(market([(100, 100.1, 99.9, 100), (98, 98.5, 97.5, 98)]), np.array([0])).iloc[0]
    assert row['gross'] == pytest.approx(-2.0)


def test_sells_are_the_mirror_image():
    row = score(market([(100, 100.1, 99.9, 100), (100, 100, 99.3, 99.5)], side=-1), np.array([0])).iloc[0]
    assert row['result'] == 'win' and row['gross'] == pytest.approx(0.6)


def test_missing_minutes_do_not_stretch_the_time_limit():
    df = candles([(100, 100.1, 99.9, 100.05), (100, 100.2, 99.9, 100.1), (103, 104, 103, 104)])
    df.index = pd.to_datetime(['2024-01-10 10:00', '2024-01-10 10:01', '2024-01-10 10:30'])
    m = Market.from_frame(df, allow_short=True)
    m.unit, m.trend = np.ones(3), np.ones(3, int)
    row = score(m, np.array([0])).iloc[0]
    assert row['result'] == 'time' and row['gross'] == pytest.approx(0.1)


def test_costs_in_units():
    scored = pd.DataFrame({'gross': [1.2], 'unit': [2.0], 'spread': [0.25]})
    assert net(scored, 'low').iloc[0] == pytest.approx((1.2 - 0.25) / 2)
    assert net(scored, 'mid').iloc[0] == pytest.approx((1.2 - 0.50) / 2)
    assert net(scored, 'high').iloc[0] == pytest.approx((1.2 - 1.00) / 2)
    wide = scored.assign(spread=0.9)
    assert net(wide, 'mid').iloc[0] == pytest.approx((1.2 - 1.10) / 2)


def test_no_entry_before_the_average_range_is_known():
    m = market([FLAT, DIP, RECLAIM, FLAT])
    m.unit[:] = np.nan
    assert find_entries(m, at_100(m, 'sweep')).tolist() == []
