"""
Trade protection: once a trade is far enough in profit, bank part of it and
move the stop on the rest so a reversal can't turn it into a full loss.

The default rule closes half at +0.5R and moves the rest's stop to entry.
This module is the one place that decides it from candles; the backtest
engine and the live paper tracker both call `step`, so their numbers agree.
The EA applies the same rule on ticks (packages/mt5-ea/GteProtect.mqh).

Conventions, all in R (multiples of the initial entry-to-stop distance):
- a stop move triggered on a candle takes effect from the next candle;
- when one candle touches both the stop and the target, the stop wins.
"""
from dataclasses import dataclass
from typing import ClassVar, Optional


@dataclass(frozen=True)
class ProtectionRule:
    enabled: bool = True
    close_fraction: float = 0.5
    trigger_r: float = 0.5
    stop_r: float = 0.0

    OFF: ClassVar["ProtectionRule"]


ProtectionRule.OFF = ProtectionRule(enabled=False)


@dataclass
class ProtectionState:
    protected: bool = False
    stop_r: float = -1.0
    banked_r: float = 0.0
    open_fraction: float = 1.0


def favourable_r(direction: str, entry: float, risk: float, price: float) -> float:
    move = price - entry if direction == 'LONG' else entry - price
    return move / risk


def blended_r(state: ProtectionState, final_leg_r: float) -> float:
    return state.banked_r + state.open_fraction * final_leg_r


def step(rule: ProtectionRule, state: ProtectionState, direction: str, entry: float,
         risk: float, tp_r: float, high: float, low: float) -> Optional[float]:
    """Process one candle after the entry candle. Returns the trade's blended
    R if it closes on this candle, else None (and may protect `state`)."""
    if direction == 'LONG':
        best, worst = favourable_r(direction, entry, risk, high), favourable_r(direction, entry, risk, low)
    else:
        best, worst = favourable_r(direction, entry, risk, low), favourable_r(direction, entry, risk, high)

    if worst <= state.stop_r:
        return blended_r(state, state.stop_r)
    if rule.enabled and not state.protected and best >= rule.trigger_r:
        # Price passes the trigger on its way to the target, so a target hit
        # on this same candle still banks the first part at the trigger.
        protect(rule, state)
    if best >= tp_r:
        return blended_r(state, tp_r)
    return None


def protect(rule: ProtectionRule, state: ProtectionState) -> None:
    state.protected = True
    state.banked_r = rule.close_fraction * rule.trigger_r
    state.open_fraction = 1.0 - rule.close_fraction
    state.stop_r = max(state.stop_r, rule.stop_r)
