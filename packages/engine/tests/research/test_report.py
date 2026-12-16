import numpy as np
import pandas as pd

from research.scalping.report import TODAY_COST, goes_forward, summarise


def trades(per_year, mean, seed=0):
    rng = np.random.default_rng(seed)
    time = pd.DatetimeIndex(np.concatenate([
        pd.date_range(f'{y}-01-02', periods=per_year, freq='1D').to_numpy() for y in range(2020, 2025)]))
    return pd.DataFrame({'time': time, 'unit': 1.0, 'gross': rng.normal(mean, 0.5, len(time)), 'spread': 0.25,
                         'result': 'win', 'both_hit': False, 'minutes': 3})


def test_todays_cost_is_taken_off_in_units():
    real = trades(200, 0.4)
    row = summarise('x', real, trades(200, 0.0, 1))
    assert np.isclose(row['net'], real['gross'].mean() - TODAY_COST)
    assert row['years_up'] == 5


def test_forward_rule_needs_every_part_and_takes_three_at_most():
    good = dict(trades=400, net=0.1, years_up=4, p=0.001)
    rows = [dict(good, name='a'), dict(good, name='b', net=0.2), dict(good, name='c', net=0.3),
            dict(good, name='d', net=0.4), dict(good, name='few', trades=299), dict(good, name='loses', net=-0.01),
            dict(good, name='patchy', years_up=3), dict(good, name='luck', p=0.5)]
    table = goes_forward(pd.DataFrame(rows))
    assert set(table.loc[table['forward'], 'name']) == {'b', 'c', 'd'}
