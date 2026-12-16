"""What happened after each entry: 0.6 unit for us or against us first,
within 10 minutes. Prices are bid; the spread is charged in costs.py."""
import numpy as np
import pandas as pd

from .indicators import Market

BARRIER = 0.6  # units, both ways
MINUTES = 10


def score(market: Market, entries: np.ndarray) -> pd.DataFrame:
    entries = np.asarray(entries, int)
    side, unit, price = market.trend[entries], market.unit[entries], market.open[entries]
    window = entries[:, None] + np.arange(MINUTES)
    exists = window < len(market)
    window = np.minimum(window, len(market) - 1)
    inside = exists & (market.time[window] - market.time[entries][:, None] < MINUTES)

    def move(values):
        return (values[window] - price[:, None]) * side[:, None]

    best = np.maximum(move(market.high), move(market.low))
    worst = np.minimum(move(market.high), move(market.low))
    barrier = (BARRIER * unit)[:, None]
    won, lost = inside & (best >= barrier), inside & (worst <= -barrier)

    rows = np.arange(len(entries))
    never = MINUTES
    win_at = np.where(won.any(1), won.argmax(1), never)
    loss_at = np.where(lost.any(1), lost.argmax(1), never)
    end = inside.sum(1) - 1
    loss = (loss_at < never) & (loss_at <= win_at)  # both in one candle counts as a loss
    win = (win_at < never) & ~loss
    stopped = np.minimum(move(market.open)[rows, np.minimum(loss_at, never - 1)], -BARRIER * unit)
    gross = np.where(loss, stopped, np.where(win, BARRIER * unit, move(market.close)[rows, end]))
    done = np.where(loss, loss_at, np.where(win, win_at, end))
    return pd.DataFrame({
        'time': market.index[entries], 'side': side, 'unit': unit, 'gross': gross,
        'result': np.where(loss, 'loss', np.where(win, 'win', 'time')),
        'minutes': market.time[window[rows, done]] - market.time[entries] + 1,
        'both_hit': (loss_at < never) & (loss_at == win_at), 'spread': market.spread[entries],
    })
