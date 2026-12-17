"""
Signal outcome decision logic.

Determines whether an open signal should be closed (TP/SL hit) or expired,
given a newly-closed candle. Mirrors BacktestEngine.check_and_close_trades()
exactly (stop-loss checked before take-profit when both would be hit by the
same candle) so live outcome tracking stays consistent with the validated
backtest numbers.
"""
import logging
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Callable, Optional

import pandas as pd

logger = logging.getLogger(__name__)


class OutcomeAction(Enum):
    NONE = "none"
    CLOSED_TP = "closed_tp"
    CLOSED_SL = "closed_sl"
    EXPIRED = "expired"


@dataclass
class OpenSignalLike:
    """Minimal view of a Signal needed to evaluate its outcome."""
    id: int
    direction: str  # "LONG" or "SHORT"
    entry_price: float
    stop_loss: float
    take_profit: float
    timestamp: datetime  # when the signal was generated (its entry candle's time)


def evaluate_signal_outcome(
    signal: OpenSignalLike,
    candle: pd.Series,
    candle_time: datetime,
    expiry_hours: Optional[float],
) -> OutcomeAction:
    """
    Decide what should happen to `signal` given a new candle.
    `expiry_hours=None` never expires (ARLB is validated that way).

    Never evaluates a candle at or before the signal's own entry time.
    """
    if candle_time <= signal.timestamp:
        return OutcomeAction.NONE

    if signal.direction == "LONG":
        if candle['low'] <= signal.stop_loss:
            return OutcomeAction.CLOSED_SL
        if candle['high'] >= signal.take_profit:
            return OutcomeAction.CLOSED_TP
    else:  # SHORT
        if candle['high'] >= signal.stop_loss:
            return OutcomeAction.CLOSED_SL
        if candle['low'] <= signal.take_profit:
            return OutcomeAction.CLOSED_TP

    # Market hours, not wall-clock: the weekend close mustn't expire a
    # signal (see utils/market_hours.py).
    if expiry_hours is None:
        return OutcomeAction.NONE
    elapsed_hours = market_hours_between(signal.timestamp, candle_time)
    if elapsed_hours > expiry_hours:
        return OutcomeAction.EXPIRED

    return OutcomeAction.NONE


import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).parent.parent))

from database.connection import DatabaseManager
from database.models import SignalStatus
from database.signal_repository import SignalRepository
from trading.protection import ProtectionRule, ProtectionState, blended_r, step as protection_step
from trading.protection_settings import read_protection_rule
from utils.market_hours import market_hours_between


class SignalOutcomeTracker:
    """
    Checks every open signal for a given symbol/timeframe against a newly
    closed candle, closing it on TP/SL hit or expiring it if it's been open
    too long. Meant to be called once per candle from the live signal loop.
    """

    def __init__(
        self,
        database_url: str,
        symbol: str,
        timeframe: str,
        expiry_hours: Optional[float],
        telegram_subscriber: Optional["object"] = None,
        protection_reader: Callable[[object], ProtectionRule] = read_protection_rule,
    ):
        self.db_manager = DatabaseManager(database_url)
        self.symbol = symbol
        self.timeframe = timeframe
        self.expiry_hours = expiry_hours
        self.telegram_subscriber = telegram_subscriber
        self.protection_reader = protection_reader

    def _notify_close(self, signal, outcome: str) -> None:
        """Best-effort close notification — never let a Telegram failure
        affect outcome tracking itself."""
        if self.telegram_subscriber is None:
            return
        r_multiple = (
            signal.pnl_pips / signal.risk_pips
            if signal.risk_pips and signal.pnl_pips is not None
            else None
        )
        try:
            self.telegram_subscriber.send_close_notification(
                reference_id=signal.reference_id,
                symbol=signal.symbol,
                direction=signal.direction.value,
                strategy_name=signal.strategy_name,
                entry_price=signal.entry_price,
                exit_price=signal.actual_exit,
                outcome=outcome,
                r_multiple=r_multiple,
                stop_loss=signal.stop_loss,
                protected=getattr(signal, 'protected_at', None) is not None,
                reply_to=getattr(signal, 'telegram_message_id', None),
            )
        except Exception:
            logger.error("Failed to send close notification", exc_info=True)

    def _notify_protect(self, signal, rule: ProtectionRule, trigger_price: float, banked_r: float) -> None:
        """Best-effort partial-profit message, as a reply to the signal."""
        if self.telegram_subscriber is None:
            return
        try:
            self.telegram_subscriber.send_protect_notification(
                reference_id=signal.reference_id,
                symbol=signal.symbol,
                entry_price=signal.entry_price,
                trigger_price=trigger_price,
                banked_r=banked_r,
                close_fraction=rule.close_fraction,
                trigger_r=rule.trigger_r,
                reply_to=getattr(signal, 'telegram_message_id', None),
            )
        except Exception:
            logger.error("Failed to send partial-profit notification", exc_info=True)

    def check_candle(self, candle: pd.Series, candle_time) -> None:
        with self.db_manager.session_scope() as session:
            repo = SignalRepository(session)
            rule = self.protection_reader(session)
            for sig in repo.get_open_signals(symbol=self.symbol, timeframe=self.timeframe):
                # A signal already protected stays on the protected path even if
                # the rule was switched off since: the broker's stop already moved.
                protectable = sig.take_profit and sig.stop_loss != sig.entry_price
                if protectable and (rule.enabled or sig.protected_at is not None):
                    self._check_protected(repo, sig, rule, candle, candle_time)
                else:
                    self._check_plain(repo, sig, candle, candle_time)

    def _check_plain(self, repo, sig, candle, candle_time) -> None:
        signal_like = OpenSignalLike(
            id=sig.id,
            direction=sig.direction.value,
            entry_price=sig.entry_price,
            stop_loss=sig.stop_loss,
            take_profit=sig.take_profit,
            timestamp=sig.timestamp,
        )
        action = evaluate_signal_outcome(signal_like, candle, candle_time, self.expiry_hours)

        if action == OutcomeAction.CLOSED_TP:
            updated = repo.close_open_signal(
                sig.id, exit_price=sig.take_profit,
                status=SignalStatus.CLOSED_TP, closed_at=candle_time,
            )
            if updated:
                self._notify_close(updated, "closed_tp")
        elif action == OutcomeAction.CLOSED_SL:
            updated = repo.close_open_signal(
                sig.id, exit_price=sig.stop_loss,
                status=SignalStatus.CLOSED_SL, closed_at=candle_time,
            )
            if updated:
                self._notify_close(updated, "closed_sl")
        elif action == OutcomeAction.EXPIRED:
            self._expire(repo, sig, candle_time, pnl_r=None)

    def _check_protected(self, repo, sig, rule: ProtectionRule, candle, candle_time) -> None:
        """Same candle rules as the backtest engine's protected path."""
        if candle_time <= sig.timestamp:
            return
        if sig.protected_at is not None and candle_time <= sig.protected_at:
            return  # this candle was already processed (protected on it)
        direction = sig.direction.value
        sign = 1 if direction == "LONG" else -1
        risk = abs(sig.entry_price - sig.stop_loss)
        tp_r = abs(sig.take_profit - sig.entry_price) / risk
        state = ProtectionState()
        if sig.protected_at is not None:
            state = ProtectionState(protected=True, stop_r=max(-1.0, rule.stop_r),
                                    banked_r=rule.close_fraction * rule.trigger_r,
                                    open_fraction=1.0 - rule.close_fraction)
        stop_before = state.stop_r
        r = protection_step(rule, state, direction, sig.entry_price, risk, tp_r,
                            high=candle['high'], low=candle['low'])
        if r is None:
            if state.protected and sig.protected_at is None:
                repo.mark_protected(sig.id, candle_time)
                self._notify_protect(sig, rule, sig.entry_price + sign * rule.trigger_r * risk, state.banked_r)
            if self.expiry_hours is not None and \
                    market_hours_between(sig.timestamp, candle_time) > self.expiry_hours:
                self._expire(repo, sig, candle_time,
                             pnl_r=blended_r(state, 0.0) if state.protected else None)
            return

        worst = candle['low'] if direction == "LONG" else candle['high']
        hit_stop = sign * (worst - sig.entry_price) / risk <= stop_before
        leg_r = stop_before if hit_stop else tp_r
        status = SignalStatus.CLOSED_SL if hit_stop else SignalStatus.CLOSED_TP
        updated = repo.close_open_signal(
            sig.id, exit_price=sig.entry_price + sign * leg_r * risk,
            status=status, closed_at=candle_time, pnl_r=r,
        )
        if updated:
            self._notify_close(updated, "closed_sl" if hit_stop else "closed_tp")

    def _expire(self, repo, sig, candle_time, pnl_r: Optional[float]) -> None:
        updated = repo.close_open_signal(
            sig.id, exit_price=None,
            status=SignalStatus.CANCELLED, closed_at=candle_time,
            note_suffix=f" [expired after {self.expiry_hours}h with no resolution]",
            pnl_r=pnl_r,
        )
        if updated:
            self._notify_close(updated, "expired")
