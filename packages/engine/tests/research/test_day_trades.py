import pytest

from research.scalping.day_trades import walk
from tests.research.helpers import candles

ROWS = [(100, 101, 99.5, 100.5), (100.5, 103, 100, 102.5), (102.5, 103, 102, 102.8)]


def test_held_to_the_exit_time():
    df = candles(ROWS)
    r = walk(df, entry=0, side=1, stop=98.0, until=df.index[2])
    assert r['gross'] == pytest.approx(2.5) and r['r'] == pytest.approx((2.5 - 0.5) / 2)


def test_stopped_out_and_gapped_through():
    df = candles(ROWS)
    assert walk(df, 0, -1, 102.0, df.index[2])['gross'] == pytest.approx(-2)
    gap = candles([ROWS[0], (95, 96, 94, 95)])
    assert walk(gap, 0, 1, 98.0, gap.index[1])['gross'] == pytest.approx(-5)
