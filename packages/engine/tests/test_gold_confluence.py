"""Gold live confluence (2026-12-17): order block + rejection wick + the
dollar and the 10-year real yield both moving the trade's way."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from backtesting.engine import TradeDirection  # noqa: E402
from signals.gold_confluence import MacroBias, bias_table, rejection_wick  # noqa: E402
from signals.gold_strategy import GoldStrategy  # noqa: E402


def test_rejection_wick():
    assert rejection_wick(o=100, h=101, l=95, c=100.5, long=True)        # long lower wick
    assert not rejection_wick(o=100, h=101, l=99.5, c=100.5, long=True)
    assert rejection_wick(o=100, h=105, l=99, c=99.5, long=False)        # long upper wick
    assert not rejection_wick(o=100, h=100, l=100, c=100, long=False)    # no range


def _series(values, start='2026-11-01'):
    return pd.Series(values, index=pd.bdate_range(start, periods=len(values)), dtype=float)


def test_bias_uses_only_values_before_the_day():
    dxy = _series(np.linspace(110, 100, 30))        # falling dollar -> gold up
    ry = _series(np.linspace(2.0, 1.0, 30))         # falling real yield -> gold up
    table = bias_table(dxy, ry)
    day = dxy.index[25]
    assert table.loc[day, 'DX'] == 1 and table.loc[day, 'RY'] == 1
    assert pd.isna(table.loc[dxy.index[20], 'DX'])  # needs 20 changes known the day before


def test_macro_bias_allows_only_the_agreed_direction():
    dxy = _series(np.linspace(110, 100, 30))
    ry = _series(np.linspace(2.0, 1.0, 30))
    bias = MacroBias(lambda: (dxy, ry))
    when = pd.Timestamp(dxy.index[25]) + pd.Timedelta(hours=10)
    assert bias.allows(when, long=True)
    assert not bias.allows(when, long=False)


def test_macro_bias_fails_closed_when_data_is_missing():
    def broken():
        raise RuntimeError('FRED down')
    assert not MacroBias(broken).allows(pd.Timestamp('2026-12-17 10:00'), long=True)


class TestStrategyWiring:
    def _strategy(self, monkeypatch, wick=True, macro=True, provider=None):
        s = GoldStrategy(config={'require_rejection_wick': wick, 'macro_filter': macro})
        s.macro_bias = provider
        idx = pd.date_range('2026-12-01', periods=60, freq='1h')
        df = pd.DataFrame({'open': 2000.0, 'high': 2001.0, 'low': 1999.0, 'close': 2000.5}, index=idx)
        df.iloc[-1] = [2000.0, 2001.0, 1994.0, 2000.5]   # long lower wick on the entry candle
        from analysis.technical import TechnicalAnalysis
        s.ta, s.df = TechnicalAnalysis(df), df
        monkeypatch.setattr(s, '_detect_order_block',
                            lambda d, i, lookback=20: {'type': 'bullish', 'low': 1995.0, 'high': 2001.0, 'index': 50})
        monkeypatch.setattr(s, '_detect_reversal_pattern', lambda d, i: None)
        return s, df

    def test_all_confluences_met(self, monkeypatch):
        allow = type('P', (), {'allows': lambda self, when, long: long})()
        s, df = self._strategy(monkeypatch, provider=allow)
        r = s._order_block_retest(df, len(df) - 1)
        assert r.triggered and r.direction == TradeDirection.LONG

    def test_macro_disagrees(self, monkeypatch):
        deny = type('P', (), {'allows': lambda self, when, long: False})()
        s, df = self._strategy(monkeypatch, provider=deny)
        assert not s._order_block_retest(df, len(df) - 1).triggered

    def test_macro_on_without_a_provider_fails_closed(self, monkeypatch):
        s, df = self._strategy(monkeypatch, provider=None)
        assert not s._order_block_retest(df, len(df) - 1).triggered

    def test_no_wick(self, monkeypatch):
        allow = type('P', (), {'allows': lambda self, when, long: True})()
        s, df = self._strategy(monkeypatch, provider=allow)
        df.iloc[-1] = [2000.0, 2001.0, 1999.8, 2000.5]
        assert not s._order_block_retest(df, len(df) - 1).triggered

    def test_defaults_are_off(self, monkeypatch):
        s, df = self._strategy(monkeypatch, wick=False, macro=False)
        df.iloc[-1] = [2000.0, 2001.0, 1999.8, 2000.5]
        assert s._order_block_retest(df, len(df) - 1).triggered
        assert GoldStrategy.DEFAULT_CONFIG['require_rejection_wick'] is False
        assert GoldStrategy.DEFAULT_CONFIG['macro_filter'] is False


def test_replay_clone_keeps_the_macro_provider():
    from services.weekly_parity import clone_strategy
    s = GoldStrategy(config={'macro_filter': True})
    s.macro_bias = object()
    assert clone_strategy(s).macro_bias is s.macro_bias
