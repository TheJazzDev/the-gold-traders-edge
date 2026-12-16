"""No new trades on NFP/FOMC days (strategy ledger, 2026-12-16)."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from backtesting.engine import Signal, TradeDirection  # noqa: E402
from backtesting.live_parity import live_gated_strategy_func  # noqa: E402
from signals.news_calendar import is_news_day, news_releases  # noqa: E402
from signals.realtime_generator import SignalValidator  # noqa: E402


def test_nfp_is_first_friday_0830_new_york():
    assert pd.Timestamp('2026-12-04 13:30') in news_releases()   # winter: 13:30 UTC
    assert pd.Timestamp('2026-07-03 12:30') in news_releases()   # summer: 12:30 UTC


def test_news_days():
    assert is_news_day(pd.Timestamp('2026-12-04 07:00'))         # NFP
    assert is_news_day(pd.Timestamp('2026-12-09 07:00'))         # FOMC decision day
    assert not is_news_day(pd.Timestamp('2026-12-08 07:00'))
    assert is_news_day(pd.Timestamp('2026-12-04 07:00', tz='UTC'))  # tz-aware works too


def _signal(when):
    return Signal(time=pd.Timestamp(when), direction=TradeDirection.LONG, entry_price=2000.0,
                  stop_loss=1990.0, take_profit=2020.0, confidence=0.9, signal_name='t')


def test_validator_skips_news_days_when_switched_on(monkeypatch):
    validator = SignalValidator(min_rr_ratio=1.5, skip_news_days=True)
    assert validator.validate(_signal('2026-12-04 07:00'), current_price=2000.0,
                              symbol='XAUUSD', timeframe='1h') is None


def test_validator_default_does_not_skip():
    validator = SignalValidator(min_rr_ratio=1.5)
    assert validator.skip_news_days is False


def test_replay_gate_skips_news_days():
    class Always:
        def evaluate(self, df, idx):
            return _signal(df.index[idx])
    idx = pd.DatetimeIndex(['2026-12-04 07:00', '2026-12-08 07:00'])
    df = pd.DataFrame({'close': [1.0, 1.0]}, index=idx)
    gated = live_gated_strategy_func(Always(), skip_news_days=True)
    assert gated(df, 0) is None
    assert gated(df, 1) is not None
