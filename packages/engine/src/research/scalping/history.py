"""Gold M1 history in UTC, with 2025 onward sealed for the one final check."""
from pathlib import Path

import pandas as pd

from .clock import server_to_utc
from .hcc import read_hcc

RAW = Path(__file__).resolve().parents[3] / 'data' / 'raw' / 'mt5'
SEALED_FROM = pd.Timestamp('2025-01-01')
OUTLIER = 0.01  # a 1% jump between two M1 closes


def drop_sealed(df: pd.DataFrame, unseal: bool) -> pd.DataFrame:
    return df if unseal else df[df.index < SEALED_FROM]


def load_gold(source: str = 'hfm', unseal: bool = False) -> pd.DataFrame:
    """`unseal=True` is only for the final check, after the choices are frozen."""
    files = sorted((RAW / source).glob('*.hcc'))
    if not files:
        raise FileNotFoundError(f'no history under {RAW / source}')
    df = pd.concat([read_hcc(f) for f in files])
    df.index = server_to_utc(df.index, source)
    df = drop_sealed(df, unseal)
    df = df[~df.index.duplicated(keep='last')].sort_index()
    return df[(df['high'] > df['low']) | (df['tick_volume'] > 1)]


def quality(df: pd.DataFrame) -> pd.DataFrame:
    """Per month: candles, gaps of 5 to 59 minutes, 1% jumps, median spread."""
    step = df.index.to_series().diff()
    jump = df['close'].pct_change().abs() > OUTLIER
    month = df.index.to_period('M')
    return pd.DataFrame({
        'candles': df['close'].groupby(month).size(),
        'gaps': ((step >= pd.Timedelta('5min')) & (step < pd.Timedelta('60min'))).groupby(month).sum(),
        'outliers': jump.groupby(month).sum(),
        'spread': df['spread'].groupby(month).median(),
    })
