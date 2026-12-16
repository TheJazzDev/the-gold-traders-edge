"""
What the broker actually did with a signal.

Kept apart from the signals table on purpose: a signal's status, exit and R
are the paper record, closed from Yahoo candles by the outcome tracker. The
demo run exists to compare that record with real fills, so the two must not
overwrite each other.
"""
import weakref

from sqlalchemy import BigInteger, Column, DateTime, Float, Integer, String, inspect

from database.models import Base, add_column_if_missing


class BrokerFill(Base):
    __tablename__ = "broker_fills"

    id = Column(Integer, primary_key=True, autoincrement=True)
    signal_id = Column(Integer, nullable=False, unique=True, index=True)
    ticket = Column(BigInteger, nullable=False)  # MT5 tickets outgrow 32 bits
    account = Column(String(40), nullable=True)
    broker_symbol = Column(String(30), nullable=False)
    lots = Column(Float, nullable=False)
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit = Column(Float, nullable=False)
    opened_at = Column(DateTime, nullable=False)

    exit_price = Column(Float, nullable=True)
    profit = Column(Float, nullable=True)  # account currency, after commission and swap
    close_reason = Column(String(20), nullable=True)  # sl, tp, manual, other
    closed_at = Column(DateTime, nullable=True)

    # Trade protection (trading/protection.py): money at risk at the fill,
    # and the partial close + stop move the EA made.
    risk_money = Column(Float, nullable=True)
    partial_lots = Column(Float, nullable=True)
    partial_price = Column(Float, nullable=True)
    protected_stop = Column(Float, nullable=True)
    protected_at = Column(DateTime, nullable=True)

_ADDED_COLUMNS = {
    'risk_money': 'FLOAT', 'partial_lots': 'FLOAT', 'partial_price': 'FLOAT',
    'protected_stop': 'FLOAT', 'protected_at': 'TIMESTAMP',
}


_ready_engines = weakref.WeakSet()  # id() could be reused by a later engine


def ensure_broker_fills_table(engine) -> None:
    """Nothing runs migrations in the deploy path (see models.py), so the
    table is created on demand. Checked once per engine per process: the EA
    endpoints call this on every poll."""
    if engine in _ready_engines:
        return
    BrokerFill.__table__.create(bind=engine, checkfirst=True)
    ensure_broker_fill_columns(engine)
    _ready_engines.add(engine)


def ensure_broker_fill_columns(engine) -> None:
    """Columns added after the table first shipped (create() skips an existing table)."""
    existing = {c['name'] for c in inspect(engine).get_columns('broker_fills')}
    for name, sql_type in _ADDED_COLUMNS.items():
        if name not in existing:
            add_column_if_missing(engine, 'broker_fills', name, sql_type)
