"""Turn scored trades into the ranked table and apply the forward rule."""
import numpy as np
import pandas as pd

from .costs import net
from .stats import compare, fdr, mean_interval

TODAY_COST = 0.13  # units: the mid cost at gold's 2025 Q4 to 2026 Q4 pace
MIN_TRADES, MIN_YEARS, MOST_FORWARD = 300, 4, 3
BLOCKS = {'Asia 00-07': (0, 7), 'London 07-12': (7, 12), 'overlap 12-16': (12, 16),
          'late 16-21': (16, 21), 'rollover 21-24': (21, 24)}


def in_units(scored: pd.DataFrame) -> pd.Series:
    return scored['gross'] / scored['unit']


def summarise(name: str, real: pd.DataFrame, fake: pd.DataFrame, seed: int = 0) -> dict:
    after = in_units(real) - TODAY_COST
    low, high = mean_interval(real['time'], after, seed)
    yearly = after.groupby(pd.DatetimeIndex(real['time']).year).mean()
    against = compare(real, fake, seed)
    return {
        'name': name, 'trades': len(real), 'win': (real['result'] == 'win').mean(),
        'fake_win': (fake['result'] == 'win').mean(), 'loss': (real['result'] == 'loss').mean(),
        'gross': in_units(real).mean(), 'fake_gross': in_units(fake).mean(),
        'better_by': against['difference'], 'better_low': against['low'], 'better_high': against['high'],
        'p': against['p'], 'net': after.mean(), 'net_low': low, 'net_high': high,
        'years_up': int((yearly > 0).sum()), 'net_low_cost': net(real, 'low').mean(),
        'net_mid_cost': net(real, 'mid').mean(), 'net_high_cost': net(real, 'high').mean(),
        'both_hit': real['both_hit'].mean(),
    }


def goes_forward(table: pd.DataFrame) -> pd.DataFrame:
    table = table.copy()
    table['real_reaction'] = fdr(table['p'])
    passes = (table['real_reaction'] & (table['net'] > 0) & (table['trades'] >= MIN_TRADES)
              & (table['years_up'] >= MIN_YEARS))
    best = table[passes].nlargest(MOST_FORWARD, 'net').index
    table['forward'] = table.index.isin(best)
    return table


def by_time_of_day(real: pd.DataFrame) -> dict:
    hour, units = pd.DatetimeIndex(real['time']).hour, in_units(real).to_numpy()
    out = {}
    for label, (start, end) in BLOCKS.items():
        inside = (hour >= start) & (hour < end)
        out[label] = (int(inside.sum()), float(units[inside].mean()) if inside.any() else np.nan)
    return out
