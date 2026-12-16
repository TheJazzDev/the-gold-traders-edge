#!/usr/bin/env python3
"""Score the seven gold day-trade ideas on 2020-2024.
Usage (from packages/engine): venv/bin/python scripts/gold_day_trades.py [hfm|fundednext]"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src'))

from research.scalping.day_trades import run_all  # noqa: E402
from research.scalping.history import load_gold  # noqa: E402
from research.scalping.stats import fdr  # noqa: E402


def describe(trades: pd.DataFrame) -> dict:
    r = trades['r'].to_numpy()
    means = r[np.random.default_rng(1).integers(0, len(r), (10000, len(r)))].mean(1)
    equity = np.r_[0, r.cumsum()]
    yearly = trades.groupby(pd.DatetimeIndex(trades['time']).year)['r'].sum()
    side = trades.groupby('side')['r'].agg(['size', 'mean'])
    return {'trades': len(r), 'win': (r > 0).mean(), 'avg_R': r.mean(), 'low': np.percentile(means, 2.5),
            'high': np.percentile(means, 97.5), 'p': (1 + (means <= 0).sum()) / 10001, 'total_R': r.sum(),
            'max_dd_R': (np.maximum.accumulate(equity) - equity).max(), 'years_up': int((yearly > 0).sum()),
            'years': ' '.join(f'{v:+.0f}' for v in yearly),
            'long': f"{side['mean'].get(1, np.nan):+.3f} ({side['size'].get(1, 0)})",
            'short': f"{side['mean'].get(-1, np.nan):+.3f} ({side['size'].get(-1, 0)})"}


def main():
    source = sys.argv[1] if len(sys.argv) > 1 else 'hfm'
    table = pd.DataFrame({k: describe(v) for k, v in run_all(load_gold(source)).items()}).T
    table['forward'] = fdr(table['p'].astype(float)) & (table['years_up'] >= 4) & (table['avg_R'] > 0)
    pd.set_option('display.width', 250)
    print(source)
    print(table.map(lambda x: round(x, 3) if isinstance(x, float) else x).to_string())


if __name__ == '__main__':
    main()
