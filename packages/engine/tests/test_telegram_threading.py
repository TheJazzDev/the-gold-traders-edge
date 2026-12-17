"""Follow-ups reply to the signal's own Telegram message (2026-12-17)."""
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

import signals.subscribers.telegram_subscriber as ts  # noqa: E402
from database.connection import DatabaseManager  # noqa: E402
from database.models import Base, Signal, SignalDirection, SignalStatus  # noqa: E402
from signals.outcome_tracker import SignalOutcomeTracker  # noqa: E402
from trading.protection import ProtectionRule  # noqa: E402


class FakeTelegram:
    def __init__(self):
        self.sent = []

    def post(self, url, json, timeout):
        self.sent.append(json)
        return SimpleNamespace(status_code=200, json=lambda: {'ok': True, 'result': {'message_id': 1000 + len(self.sent)}},
                               text='')


@pytest.fixture
def env(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 't.db'}"
    db = DatabaseManager(url)
    Base.metadata.create_all(db.engine)
    fake = FakeTelegram()
    monkeypatch.setattr(ts.requests, 'post', fake.post)
    sub = ts.TelegramSubscriber(bot_token='x', chat_id='1', database_url=url)
    return url, db, fake, sub


def _row(db, **kw):
    with db.session_scope() as s:
        row = Signal(reference_id='Gold #142', timestamp=datetime(2026, 12, 17, 10), symbol='XAUUSD', timeframe='1h',
                     strategy_name='Order Block Retest', direction=SignalDirection.LONG, entry_price=2000.0,
                     stop_loss=1990.0, take_profit=2020.0, confidence=0.7, risk_pips=100.0,
                     status=SignalStatus.PENDING, **kw)
        s.add(row)
        s.flush()
        return row.id


def test_signal_message_id_is_saved(env):
    url, db, fake, sub = env
    signal_id = _row(db)
    validated = SimpleNamespace(direction='LONG', symbol='XAUUSD', strategy_name='Order Block Retest', timeframe='1h',
                                timestamp=datetime(2026, 12, 17, 10), entry_price=2000.0, stop_loss=1990.0,
                                take_profit=2020.0, risk_reward_ratio=2.0, confidence=0.7, notes='',
                                reference_id='Gold #142')
    assert sub.send_signal(validated)
    with db.session_scope() as s:
        assert s.get(Signal, signal_id).telegram_message_id == 1001


def test_follow_ups_reply_to_the_signal_and_partial_profit_is_sent(env):
    url, db, fake, sub = env
    _row(db, telegram_message_id=555)
    tracker = SignalOutcomeTracker(database_url=url, symbol='XAUUSD', timeframe='1h', expiry_hours=None,
                                   telegram_subscriber=sub, protection_reader=lambda session: ProtectionRule())
    tracker.check_candle(pd.Series({'high': 2006.0, 'low': 2001.0}), candle_time=datetime(2026, 12, 17, 11))
    tracker.check_candle(pd.Series({'high': 2021.0, 'low': 2002.0}), candle_time=datetime(2026, 12, 17, 12))
    assert len(fake.sent) == 2
    protect, close = fake.sent
    assert protect['text'].startswith('🛡️ <b>Gold #142</b> · half closed at +0.5R (2005.00)')
    assert close['text'].startswith('✅ <b>Gold #142</b> · target hit 2020.00 · <b>+1.25R</b>')
    for msg in fake.sent:
        assert msg['reply_parameters'] == {'message_id': 555, 'allow_sending_without_reply': True}


def test_no_saved_message_id_sends_without_reply(env):
    url, db, fake, sub = env
    _row(db)
    tracker = SignalOutcomeTracker(database_url=url, symbol='XAUUSD', timeframe='1h', expiry_hours=None,
                                   telegram_subscriber=sub, protection_reader=lambda session: ProtectionRule.OFF)
    tracker.check_candle(pd.Series({'high': 2001.0, 'low': 1989.0}), candle_time=datetime(2026, 12, 17, 11))
    assert 'reply_parameters' not in fake.sent[0]
    assert fake.sent[0]['text'].startswith('❌ <b>Gold #142</b> · stopped out 1990.00')
