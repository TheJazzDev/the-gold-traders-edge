#!/usr/bin/env python3
"""
Which of the 22 fixed levels and events does gold react to on M1/M5?

Explores 2020-2024 only; 2025 onward stays sealed. See
docs/superpowers/specs/2026-12-16-gold-scalping-design.md.

Usage (from packages/engine):
    venv/bin/python scripts/scalp_reactions.py --source hfm --out reactions.csv
"""
import argparse
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

from research.scalping.entries import find_entries  # noqa: E402
from research.scalping.fakes import fake_levels, matched_controls  # noqa: E402
from research.scalping.history import load_gold  # noqa: E402
from research.scalping.indicators import Market  # noqa: E402
from research.scalping.levels import build_levels  # noqa: E402
from research.scalping.outcomes import score  # noqa: E402
from research.scalping.report import by_time_of_day, goes_forward, in_units, summarise  # noqa: E402

SEED = 20261216


def scored_levels(market: Market, levels) -> dict:
    return {name: score(market, find_entries(market, c)) for name, c in levels.items()}


def against_trend(market: Market) -> pd.Series:
    """For comparison only: the same entries taken against the trend."""
    turned = replace(market, trend=-market.trend)
    return pd.Series({name: in_units(s).mean() for name, s in scored_levels(turned, build_levels(turned)).items()})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', default='hfm', choices=['hfm', 'fundednext'])
    parser.add_argument('--fakes', type=int, default=10)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()

    market = Market.from_frame(load_gold(args.source))
    print(f'{args.source}: {len(market)} candles, {market.index[0]} to {market.index[-1]}', flush=True)
    levels = build_levels(market)
    real = scored_levels(market, levels)
    fakes = {name: [] for name in levels}
    for i, fake in enumerate(fake_levels(market, args.fakes, SEED)):
        for name, result in scored_levels(market, {n: c for n, c in fake.items() if c.kind != 'open'}).items():
            fakes[name].append(result)
        print(f'fake set {i + 1}/{args.fakes}', flush=True)
    for name, candidate in levels.items():
        if candidate.kind == 'open':
            controls = matched_controls(market, find_entries(market, candidate), args.fakes, SEED)
            fakes[name].append(score(market, controls))

    rows = [summarise(name, real[name], pd.concat(fakes[name]), SEED) for name in levels]
    table = goes_forward(pd.DataFrame(rows))
    table['against_trend'] = table['name'].map(against_trend(market))
    table = table.sort_values('better_by', ascending=False)
    table.to_csv(args.out, index=False)
    pd.set_option('display.width', 250)
    print(table[['name', 'trades', 'win', 'fake_win', 'gross', 'fake_gross', 'better_by', 'better_low', 'better_high',
                 'p', 'net', 'net_high', 'years_up', 'real_reaction', 'forward', 'against_trend', 'both_hit']]
          .round(3).to_string(index=False))
    print('\nAverage result before costs, in units, by UTC time of day (trades)')
    print(pd.DataFrame({name: {k: f'{v[1]:+.3f} ({v[0]})' for k, v in by_time_of_day(real[name]).items()}
                        for name in table['name']}).T.to_string())


if __name__ == '__main__':
    main()
