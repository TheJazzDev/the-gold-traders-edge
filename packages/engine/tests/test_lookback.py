import json
from pathlib import Path

from signals.lookback import live_lookback_periods

CONFIGS = Path(__file__).resolve().parent.parent / 'tuned_configs'


def _config(name):
    return json.loads((CONFIGS / name).read_text())['config']


def test_trend_gated_forex_fetches_the_ema_warmup():
    # B4 reads the last 600 candles (3 x EMA200); fewer and it fails closed,
    # so a replay with only 200 candles of history never takes an FX trade.
    assert live_lookback_periods(_config('gbpusd_1h.json')) == 650
    assert live_lookback_periods(_config('eurusd_1h.json')) == 650


def test_ungated_forex_keeps_the_200_floor():
    assert live_lookback_periods(_config('usdjpy_1h.json')) == 200


def test_gold_sizes_above_trend_lookback():
    cfg = _config('1h.json')
    assert live_lookback_periods(cfg) == max(200, cfg['trend_lookback'] + 50)
