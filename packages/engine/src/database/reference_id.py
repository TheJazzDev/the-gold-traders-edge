"""
Signal reference IDs a person can read and say: a running number per market,
e.g. "Gold #142", "EURUSD #58". Used in Telegram, the dashboard and when
talking about a trade. Signals before 2026-12-17 keep their old IDs
("OBR-0904-01"); they still count towards the numbering.
"""
import re

from sqlalchemy.orm import Session

from database.models import Signal

MARKET_NAMES = {"XAUUSD": "Gold"}


def market_name(symbol: str) -> str:
    return MARKET_NAMES.get(symbol, symbol)


def generate_reference_id(session: Session, symbol: str) -> str:
    """Next number for this market: one more than both the number of its
    signals so far and the highest number already used (so a gap left by a
    deleted row never makes a number repeat)."""
    name = market_name(symbol)
    rows = session.query(Signal.reference_id).filter(Signal.symbol == symbol).all()
    pattern = re.compile(rf"^{re.escape(name)} #(\d+)$")
    used = [int(m.group(1)) for (ref,) in rows if ref and (m := pattern.match(ref))]
    return f"{name} #{max([len(rows)] + used) + 1}"
