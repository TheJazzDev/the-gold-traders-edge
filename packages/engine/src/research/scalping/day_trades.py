"""Seven gold ideas held for hours (design: 2026-12-16-gold-day-trades)."""
import numpy as np
import pandas as pd

from .clock import NEW_YORK, utc_to_zone
from .costs import cost

LONDON = 'Europe/London'
RANGE_DAYS, MIN_STOP, WIDE_STOP, MOMENTUM = 20, 0.15, 0.5, 0.25
OVERNIGHT_LONG = 0.06  # a year


def walk(df, entry: int, side: int, stop: float, until, nights_cost: float = 0.0) -> dict:
    """Enter at candle `entry`'s open, leave at the stop or at the close of
    the last candle that starts before `until` (or exactly on it)."""
    end = df.index.searchsorted(until, side='right')
    price = df['open'].iat[entry]
    low = df['low'].to_numpy()[entry:end] if side == 1 else -df['high'].to_numpy()[entry:end]
    hit = low <= side * stop
    if hit.any():
        at = entry + hit.argmax()
        out = side * min(side * stop, side * df['open'].iat[at])
    else:
        at, out = end - 1, df['close'].iat[end - 1]
    gross = side * (out - price)
    charge = float(cost(df['spread'].iloc[[entry]], 'mid').iloc[0])
    if side == 1:
        charge += nights_cost * price * (df.index[at] - df.index[entry]).total_seconds() / (365 * 86400)
    return {'time': df.index[entry], 'out': df.index[at], 'side': side, 'gross': gross,
            'r': (gross - charge) / abs(price - stop)}


def trading_days(df: pd.DataFrame) -> pd.DataFrame:
    """Daily candles (18:00 New York start) with first/last row numbers and A,
    the average range of the 20 days before."""
    day = (utc_to_zone(df.index, NEW_YORK) + pd.Timedelta(hours=6)).normalize()
    rows = pd.Series(np.arange(len(df)), index=df.index)
    days = df.groupby(day).agg(open=('open', 'first'), high=('high', 'max'), low=('low', 'min'),
                               close=('close', 'last'), candles=('close', 'size'))
    grouped = rows.groupby(day)
    days['first'], days['last'] = grouped.first(), grouped.last()
    days = days[days['candles'] > 600]
    days['range'] = (days['high'] - days['low']).rolling(RANGE_DAYS).mean().shift(1)
    return days.dropna()


def _at(day, clock: str, zone: str, before: int = 0) -> pd.Timestamp:
    local = pd.Timestamp(f'{(day - pd.Timedelta(days=before)).date()} {clock}')
    return local.tz_localize(zone).tz_convert('UTC').tz_localize(None)


def breakout(start, end, zone, latest):
    def run(df, days):
        for day, d in days.iterrows():
            a, b, c = (df.index.searchsorted(_at(day, t, zone)) for t in (start, end, latest))
            if b - a < 20 or c <= b:
                continue
            high, low = df['high'].iloc[a:b].max(), df['low'].iloc[a:b].min()
            close = df['close'].to_numpy()[b:c]
            outside = (close > high) | (close < low)
            entry = b + outside.argmax() + 1
            if not outside.any() or entry >= len(df):
                continue
            side = 1 if close[entry - 1 - b] > high else -1
            price = df['open'].iat[entry]
            room = max(side * (price - (low if side == 1 else high)), MIN_STOP * d['range'])
            yield walk(df, entry, side, price - side * room, _at(day, '15:59', NEW_YORK))
    return run


def clock_trade(enter, leave, zone, side, before=0):
    def run(df, days):
        for day, d in days.iterrows():
            at = _at(day, enter, zone, before)
            entry, until = df.index.searchsorted(at), _at(day, leave, zone)
            if entry >= len(df) or df.index[entry] - at > pd.Timedelta('15min'):
                continue
            yield walk(df, entry, side, df['open'].iat[entry] - side * WIDE_STOP * d['range'], until)
    return run


def day_momentum(df, days):
    for day, d in days.iterrows():
        entry = df.index.searchsorted(_at(day, '12:00', NEW_YORK))
        if entry > int(d['last']):
            continue
        moved = df['open'].iat[entry] - d['open']
        if abs(moved) < MOMENTUM * d['range']:
            continue
        side = int(np.sign(moved))
        yield walk(df, entry, side, df['open'].iat[entry] - side * WIDE_STOP * d['range'],
                   _at(day, '15:59', NEW_YORK))


def trend(df, days):
    high20, low20 = days['high'].rolling(20).max().shift(1), days['low'].rolling(20).min().shift(1)
    high10, low10 = days['high'].rolling(10).max().shift(1), days['low'].rolling(10).min().shift(1)
    i = 20
    while i < len(days) - 1:
        close = days['close'].iat[i]
        side = 1 if close > high20.iat[i] else -1 if close < low20.iat[i] else 0
        if side == 0:
            i += 1
            continue
        entry = int(days['first'].iat[i + 1])
        stop = df['open'].iat[entry] - side * 2 * days['range'].iat[i + 1]
        j = i + 1
        while j < len(days) - 1:
            c = days['close'].iat[j]
            if (side == 1 and c < low10.iat[j]) or (side == -1 and c > high10.iat[j]):
                break
            j += 1
        trade = walk(df, entry, side, stop, df.index[int(days['last'].iat[j])], OVERNIGHT_LONG)
        yield trade
        i = max(i + 1, int(np.searchsorted(days['last'].to_numpy(), df.index.searchsorted(trade['out']))))


IDEAS = {
    'London breakout': breakout('08:00', '08:30', LONDON, '12:00'),
    'New York breakout': breakout('08:30', '09:00', NEW_YORK, '12:00'),
    'Asian range breakout': breakout('00:00', '07:00', 'UTC', '12:00'),
    'Asian hours long': clock_trade('19:00', '02:59', NEW_YORK, 1, before=1),
    'before the London fix, short': clock_trade('14:00', '14:59', LONDON, -1),
    'day momentum': day_momentum,
    '20-day trend': trend,
}


def run_all(df: pd.DataFrame) -> dict:
    days = trading_days(df)
    return {name: pd.DataFrame(idea(df, days)) for name, idea in IDEAS.items()}
