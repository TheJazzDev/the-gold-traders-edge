import numpy as np
import pandas as pd
import pytest

from research.scalping.entries import breakouts, find_entries
from research.scalping.fakes import daily_shift, fake_levels, matched_controls
from research.scalping.indicators import Market
from research.scalping.levels import build_levels
from research.scalping.outcomes import score
from research.scalping.stats import compare, fdr
from tests.research.helpers import random_walk


def test_fakes_stay_one_to_three_units_away_and_hold_still_all_day():
    market = Market.from_frame(random_walk())
    shift = daily_shift(market, seed=3)
    day = market.time // 1440
    usable = np.isfinite(shift)
    first_unit = pd.Series(market.unit).groupby(day).transform('first').to_numpy()
    size = np.abs(shift[usable] / first_unit[usable])
    assert size.min() >= 1 and size.max() <= 3
    assert pd.Series(shift[usable]).groupby(day[usable]).nunique().max() == 1
    assert (shift[usable] > 0).any() and (shift[usable] < 0).any()


def test_fake_round_numbers_are_never_real_ones():
    market = Market.from_frame(random_walk())
    for fake in fake_levels(market, n=5, seed=1):
        level = fake['$10 steps'].level
        ok = np.isfinite(level)
        distance = np.abs(level[ok] - np.round(level[ok] / 10) * 10)
        assert ok.any() and (distance >= 0.3 * market.unit[ok] - 1e-9).all()


def test_fake_round_numbers_are_touched_about_as_often_as_real_ones():
    market = Market.from_frame(random_walk())
    real = len(find_entries(market, build_levels(market)['$10 steps']))
    fakes = [len(find_entries(market, f['$10 steps'])) for f in fake_levels(market, n=10, seed=1)]
    assert 0.5 * real < np.mean(fakes) < 2 * real


def test_controls_match_month_and_direction():
    market = Market.from_frame(random_walk())
    entries = breakouts(market)[200:260]
    controls = matched_controls(market, entries, n=5, seed=1)
    assert len(controls) == 300 and not set(controls) & set(entries)
    np.testing.assert_array_equal(market.trend[controls], np.repeat(market.trend[entries], 5))


def scored(values, days):
    return pd.DataFrame({'gross': values, 'unit': 1.0, 'time': pd.Timestamp('2024-01-01') + pd.to_timedelta(days, 'D')})


def test_compare_sees_a_real_difference_and_not_a_missing_one():
    rng = np.random.default_rng(0)
    days = np.arange(600) % 200
    fake = scored(rng.normal(0, 0.6, 600), days)
    better = compare(scored(rng.normal(0.2, 0.6, 600), days), fake, seed=1)
    same = compare(scored(rng.normal(0, 0.6, 600), days), fake, seed=1)
    assert better['p'] < 0.01 and better['low'] > 0
    assert better['difference'] == pytest.approx(0.2, abs=0.08)
    assert same['p'] > 0.05


def test_many_trades_on_one_day_do_not_count_as_many_days():
    rng = np.random.default_rng(0)
    fake = scored(rng.normal(0, 0.6, 600), np.arange(600) % 200)
    one_lucky_day = scored(np.r_[rng.normal(0, 0.6, 100), np.full(100, 0.6)], np.r_[np.arange(100), np.full(100, 5)])
    assert compare(one_lucky_day, fake, seed=1)['p'] > 0.05


def test_fdr_by_hand():
    # limits for 5 tests at 10%: 0.02, 0.04, 0.06, 0.08, 0.10
    assert fdr([0.50, 0.01, 0.055, 0.045, 0.30], 0.10).tolist() == [False, True, True, True, False]
    assert not fdr([0.2, 0.3], 0.10).any()


def test_pure_noise_is_not_called_a_reaction():
    p = []
    for seed in range(4):
        market = Market.from_frame(random_walk(seed=seed))
        fakes = list(fake_levels(market, n=5, seed=seed))
        for name, candidate in build_levels(market).items():
            if candidate.kind == 'open':
                continue
            real = score(market, find_entries(market, candidate))
            fake = pd.concat([score(market, find_entries(market, f[name])) for f in fakes])
            if len(real) >= 20:
                p.append(compare(real, fake, seed=seed)['p'])
    assert len(p) > 40
    assert np.mean(np.array(p) < 0.05) < 0.15


def plant_bounce(frame, step=10, per_minute=0.15, wait=2, lasts=10):
    """After each visit to a round number, push price back the way it came."""
    values = frame[['open', 'high', 'low', 'close']].to_numpy().copy()
    lift, push, since = 0.0, 0, 99
    for i in range(len(values)):
        since += 1
        if wait <= since < wait + lasts:
            lift += per_minute * push
        values[i] += lift
        level = np.round(values[i, 3] / step) * step
        if i > 10 and since > 30 and abs(values[i, 3] - level) < 0.4:
            push, since = (1 if values[i - 10, 3] > level else -1), 0
    return frame.assign(**dict(zip(['open', 'high', 'low', 'close'], values.T)))


def test_a_planted_bounce_at_round_numbers_is_found():
    market = Market.from_frame(plant_bounce(random_walk(60000, seed=5)))
    real = score(market, find_entries(market, build_levels(market)['$10 steps']))
    fake = pd.concat([score(market, find_entries(market, f['$10 steps'])) for f in fake_levels(market, 5, 1)])
    result = compare(real, fake, seed=1)
    assert result['p'] < 0.01 and result['difference'] > 0.1
