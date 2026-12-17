"""
Signal reference IDs a person can read and say: a running number per
market, e.g. "Gold #142", "EURUSD #58" (2026-12-17; replaced "OBR-0904-01").
"""
import sys
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from database.models import Base, Signal, SignalDirection, SignalStatus
from database.reference_id import generate_reference_id, market_name


@pytest.fixture
def session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'reference_id.db'}")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    sess = SessionLocal()
    yield sess
    sess.close()


def insert_signal(session, symbol, reference_id=None):
    signal = Signal(
        reference_id=reference_id, timestamp=datetime(2026, 12, 17, 10), symbol=symbol, timeframe="1h",
        strategy_name="Order Block Retest", direction=SignalDirection.SHORT,
        entry_price=2000.0, stop_loss=2010.0, take_profit=1980.0, status=SignalStatus.PENDING,
    )
    session.add(signal)
    session.commit()
    return signal


def test_market_names():
    assert market_name("XAUUSD") == "Gold"
    assert market_name("EURUSD") == "EURUSD"


def test_first_signal_of_a_market_is_number_one(session):
    assert generate_reference_id(session, "XAUUSD") == "Gold #1"


def test_numbering_continues_from_the_market_history(session):
    insert_signal(session, "XAUUSD", "OBR-1215-01")   # old-style IDs still count
    insert_signal(session, "XAUUSD", "Gold #2")
    assert generate_reference_id(session, "XAUUSD") == "Gold #3"


def test_each_market_has_its_own_numbers(session):
    insert_signal(session, "XAUUSD", "Gold #1")
    assert generate_reference_id(session, "EURUSD") == "EURUSD #1"


def test_number_never_reused_after_a_gap(session):
    insert_signal(session, "XAUUSD", "Gold #7")       # e.g. earlier rows deleted
    assert generate_reference_id(session, "XAUUSD") == "Gold #8"
