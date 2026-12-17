"""
Telegram message bodies (HTML parse mode), kept apart from the sending
logic in telegram_subscriber.py. Short by design (2026-12-17 redesign): a
signal is a few lines; each follow-up (partial profit, target, stop) is a
small message sent as a reply to the signal. All pip/price/dollar math goes through
`instruments`, so a forex signal is never rendered with gold's pip size.
"""

from typing import Optional

from instruments import format_price, lot_size_pnl, price_to_pips


STRATEGY_NAMES = {
    "Order Block Retest": "Order block",
    "Asian Range London Breakout": "London breakout",
}


def _label(reference_id: Optional[str]) -> str:
    return reference_id or "this signal"


def _per_lot(symbol: str, move: float, price: float) -> float:
    """Dollars for 0.01 lot over a price move (signed)."""
    return lot_size_pnl(symbol, move, lot_sizes=(0.01,), price=price)[0][1]


def _is_gold(symbol: str) -> bool:
    return symbol.upper().startswith("XAU")


def format_signal_message(signal) -> str:
    """New-signal message. `signal` is a ValidatedSignal (or anything with
    the same attributes). Kept to a few lines: what, where, how much."""
    symbol = signal.symbol
    long = signal.direction == "LONG"
    risk = abs(signal.entry_price - signal.stop_loss)
    reward = abs(signal.take_profit - signal.entry_price)
    reference = getattr(signal, "reference_id", None) or symbol
    lines = [
        f"{'🟢' if long else '🔴'} <b>{'BUY' if long else 'SELL'} {reference}</b>",
        f"Entry {format_price(symbol, signal.entry_price)} · SL {format_price(symbol, signal.stop_loss)} · "
        f"TP {format_price(symbol, signal.take_profit)}",
    ]
    if not _is_gold(symbol):
        lines.append(f"Stop {price_to_pips(symbol, risk):.1f} pips · Target {price_to_pips(symbol, reward):.1f} pips "
                     f"(1:{signal.risk_reward_ratio:.1f})")
    lines.append(f"Per 0.01 lot: risk ${abs(_per_lot(symbol, -risk, signal.stop_loss)):,.2f} · "
                 f"reward ${_per_lot(symbol, reward, signal.take_profit):,.2f}")
    strategy = STRATEGY_NAMES.get(signal.strategy_name, signal.strategy_name)
    lines.append(f"{strategy} · {signal.timeframe.upper()} · {signal.timestamp:%d %b %H:%M} UTC")
    return "\n".join(lines)


def format_protect_message(
    *,
    reference_id: Optional[str],
    symbol: str,
    entry_price: float,
    trigger_price: float,
    banked_r: float,
    close_fraction: float = 0.5,
    trigger_r: float = 0.5,
) -> str:
    """Trade protection closed part of the trade and moved the stop."""
    part = "half" if abs(close_fraction - 0.5) < 1e-9 else f"{close_fraction:.0%}"
    return (f"🛡️ <b>{_label(reference_id)}</b> · {part} closed at +{trigger_r:g}R "
            f"({format_price(symbol, trigger_price)})\n"
            f"Stop moved to entry {format_price(symbol, entry_price)} · +{banked_r:.2f}R banked")


def format_close_message(
    *,
    reference_id: Optional[str],
    symbol: str,
    direction: str,
    strategy_name: str,
    entry_price: float,
    exit_price: Optional[float],
    outcome: str,
    r_multiple: Optional[float],
    stop_loss: Optional[float] = None,
    protected: bool = False,
) -> str:
    """Result of a signal, sent as a reply to it. outcome: "closed_tp",
    "closed_sl" or "expired". With `protected`, part was banked earlier, so
    the money line counts both parts (r_multiple x the entry-to-stop distance)."""
    label = f"<b>{_label(reference_id)}</b>"
    if outcome == "expired" or exit_price is None:
        return f"⌛ {label} · expired with no result"
    r_text = f"<b>{r_multiple:+.2f}R</b>" if r_multiple is not None else ""
    price = format_price(symbol, exit_price)
    if outcome == "closed_tp":
        head = f"✅ {label} · target hit {price} · {r_text}"
    elif protected:
        head = f"⚪ {label} · rest closed at entry {price} · {r_text}"
    else:
        head = f"❌ {label} · stopped out {price} · {r_text}"
    move = exit_price - entry_price if direction == "LONG" else entry_price - exit_price
    if protected and r_multiple is not None and stop_loss is not None:
        move = r_multiple * abs(entry_price - stop_loss)
    money = _per_lot(symbol, move, exit_price)
    sign = "+" if money >= 0 else "-"
    pips = "" if _is_gold(symbol) else f" ({price_to_pips(symbol, move):+.1f} pips)"
    lines = [head, f"Per 0.01 lot: {sign}${abs(money):,.2f}{pips}"]
    if protected and outcome == "closed_tp":
        lines.append("Includes the half banked earlier")
    return "\n".join(lines)
