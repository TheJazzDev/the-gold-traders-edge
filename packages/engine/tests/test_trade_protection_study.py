"""walk_on re-walks a 1H trade's exit on finer candles under a protection rule."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))
sys.path.insert(0, str(Path(__file__).parent.parent / 'scripts'))

from backtesting.engine import TradeDirection, TradeStatus  # noqa: E402
from trading.protection import ProtectionRule  # noqa: E402
from trade_protection_study import walk_on  # noqa: E402

ENTRY = pd.Timestamp('2026-01-05 07:00')  # 1H entry candle opens 07:00, closes 08:00


def trade(status=TradeStatus.CLOSED_SL, exit_time=None):
    return SimpleNamespace(direction=TradeDirection.LONG, entry_price=100.0, stop_loss=90.0, take_profit=120.0,
                           entry_time=ENTRY, exit_time=exit_time, status=status)


def m15(rows, start='2026-01-05 07:00'):
    idx = pd.date_range(start, periods=len(rows), freq='15min')
    return pd.DataFrame([{'high': h, 'low': lo} for h, lo in rows], index=idx)


def test_candles_inside_the_entry_hour_are_skipped():
    # 07:00-07:45 belong to the entry candle: a stop-out there must not count
    candles = m15([(100, 80), (100, 80), (100, 80), (100, 80), (121, 100)])
    assert walk_on(candles, trade(), ProtectionRule.OFF, '1h') == pytest.approx(2.0)


def test_protection_on_m15():
    candles = m15([(100, 100)] * 4 + [(106, 101), (103, 99)])
    assert walk_on(candles, trade(), ProtectionRule(), '1h') == pytest.approx(0.25)


def test_unresolved_trade_is_none():
    assert walk_on(m15([(100, 100)] * 6), trade(), ProtectionRule(), '1h') is None


def test_expired_trade_stops_at_its_expiry():
    # live expires after checking the 08:00 1H candle, i.e. M15 08:00-08:45; 09:00 is too late
    candles = m15([(100, 100)] * 8 + [(121, 100)])
    expired = trade(TradeStatus.EXPIRED, exit_time=pd.Timestamp('2026-01-05 08:00'))
    assert walk_on(candles, expired, ProtectionRule.OFF, '1h') is None
