"""Signal Models - Pydantic schemas for signal data"""

from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field


class BrokerFillResponse(BaseModel):
    """What the broker really did with a signal. Kept apart from the paper
    fields on SignalResponse, which the outcome tracker fills from candles."""
    ticket: int
    lots: float
    entry_price: float
    stop_loss: float
    take_profit: float
    opened_at: datetime
    exit_price: Optional[float] = None
    profit: Optional[float] = None  # account currency, after commission and swap
    close_reason: Optional[str] = None  # sl, tp, manual, other
    closed_at: Optional[datetime] = None
    r_multiple: Optional[float] = None  # from the broker's entry, stop and exit
    partial_lots: Optional[float] = None    # trade protection closed this much early
    protected_at: Optional[datetime] = None


class SignalResponse(BaseModel):
    """Single signal response model"""
    id: int
    reference_id: Optional[str] = None  # e.g. "OBR-0904-01"; null for signals created before this existed
    timestamp: datetime
    symbol: str
    timeframe: str
    strategy_name: str
    direction: str  # LONG or SHORT
    entry_price: float
    stop_loss: float
    take_profit: float
    confidence: float = Field(ge=0, le=1)
    status: str  # pending, active, closed_tp, closed_sl, closed_manual, cancelled

    # Risk metrics
    risk_reward_ratio: Optional[float] = None
    risk_pips: Optional[float] = None
    reward_pips: Optional[float] = None

    # MT5 execution data
    mt5_ticket: Optional[int] = None
    actual_entry: Optional[float] = None
    actual_exit: Optional[float] = None
    executed_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None

    # Performance
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    pnl_pips: Optional[float] = None
    protected_at: Optional[datetime] = None  # trade protection banked part of it (paper)

    # Additional info
    notes: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    # The real order, when the EA placed one
    broker: Optional[BrokerFillResponse] = None

    class Config:
        from_attributes = True  # For SQLAlchemy compatibility


class SignalList(BaseModel):
    """List of signals with metadata"""
    total: int
    signals: List[SignalResponse]
    page: int = 1
    page_size: int = 50


class PriceUpdate(BaseModel):
    """Real-time price update"""
    symbol: str
    price: float
    timestamp: datetime
    change: Optional[float] = None
    change_pct: Optional[float] = None


class ServiceStatus(BaseModel):
    """Signal service status"""
    status: str  # running, stopped, error
    uptime_hours: Optional[float] = None
    candles_processed: int = 0
    signals_generated: int = 0
    signal_rate: Optional[float] = None
    last_candle_time: Optional[datetime] = None
    next_candle_time: Optional[datetime] = None
    current_price: Optional[float] = None
    datafeed_type: Optional[str] = None
    symbol: Optional[str] = None
    timeframe: Optional[str] = None


class PerformanceStats(BaseModel):
    """
    Signal performance statistics.

    There is no real dollar account behind these signals yet, so edge is
    measured over resolved (TP/SL) signals in R-multiples (pnl_pips /
    risk_pips) rather than dollar P&L — see
    SignalRepository.get_performance_stats().
    """
    total_signals: int
    total_closed: int
    win_count: int
    loss_count: int
    win_rate: float
    avg_r_multiple: float
    net_r_multiple: float
    profit_factor: Optional[float] = None  # None = undefined (no losses yet), not 0
    largest_win_r: float
    largest_loss_r: float
