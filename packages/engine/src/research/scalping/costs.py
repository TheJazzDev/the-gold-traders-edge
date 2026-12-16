"""Round-trip trading cost per trade, in dollars an ounce."""
import pandas as pd

SPREAD_FLOOR, SLIPPAGE, HIGH = 0.30, 0.20, 1.00
LEVELS = ('low', 'mid', 'high')


def cost(spread: pd.Series, level: str) -> pd.Series:
    if level == 'low':
        return spread
    if level == 'mid':
        return spread.clip(lower=SPREAD_FLOOR) + SLIPPAGE
    if level == 'high':
        return spread.clip(lower=HIGH)
    raise ValueError(level)


def net(scored: pd.DataFrame, level: str) -> pd.Series:
    """Result after costs, in units."""
    return (scored['gross'] - cost(scored['spread'], level)) / scored['unit']
