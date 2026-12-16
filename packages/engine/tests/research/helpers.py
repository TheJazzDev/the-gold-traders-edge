import numpy as np
import pandas as pd


def random_walk(minutes=20000, seed=1, start='2024-01-08 00:00', step=0.4, price=2000.0):
    """Weekday M1 candles with no pattern in them."""
    rng = np.random.default_rng(seed)
    index = pd.date_range(start, periods=minutes * 2, freq='1min')
    index = index[index.dayofweek < 5][:minutes]
    path = price + np.cumsum(rng.normal(0, step / 2, (minutes, 4)).ravel())
    path = path.reshape(minutes, 4)
    df = pd.DataFrame({'open': path[:, 0], 'high': path.max(1), 'low': path.min(1), 'close': path[:, 3],
                       'tick_volume': 50, 'spread': 0.25}, index=index)
    return df


def candles(rows, start='2024-01-10 10:00', spread=0.25):
    """Candles from (open, high, low, close) rows, one a minute."""
    df = pd.DataFrame(rows, columns=['open', 'high', 'low', 'close'], dtype=float,
                      index=pd.date_range(start, periods=len(rows), freq='1min'))
    return df.assign(tick_volume=50, spread=spread)
