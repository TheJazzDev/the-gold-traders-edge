"""
How many candles of history a live worker fetches for a strategy config.

Live and the parity replay must agree on this. The replay once derived it
separately and skipped the trend gate's warm-up: it gave FX 200 candles
where B4 needs 600, so the gate always said SIDEWAYS and the replay never
took an FX trade (12-04 parity reported both live FX trades as "live only").
"""
from analysis.trend_gate import warmup_candles


def live_lookback_periods(config: dict) -> int:
    # GoldStrategy refuses to evaluate until current_idx >= trend_lookback;
    # ForexSessionStrategy has no trend_lookback, its own gate is
    # lookback_candles + atr_period.
    if 'trend_lookback' in config:
        min_gate = config['trend_lookback']
    else:
        min_gate = config.get('lookback_candles', 0) + config.get('atr_period', 0)
    # The trend gate reads a fixed EMA warm-up window and fails closed with
    # fewer candles, so fetch at least that.
    if config.get('htf_trend_filter'):
        min_gate = max(min_gate, warmup_candles(config['trend_ema_period']))
    return max(200, min_gate + 50)
