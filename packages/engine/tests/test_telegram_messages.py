"""Telegram messages (2026-12-17 redesign): short, one ID style ("Gold #142"),
follow-ups are separate small messages sent as replies to the signal."""

from datetime import datetime
from types import SimpleNamespace

from signals.subscribers.telegram_messages import (
    format_close_message,
    format_protect_message,
    format_signal_message,
)


def _signal(**kw):
    base = dict(
        direction="LONG", symbol="EURUSD", strategy_name="Asian Range London Breakout",
        timeframe="1h", timestamp=datetime(2026, 9, 24, 7),
        entry_price=1.1397310495376587, stop_loss=1.1369849562644958,
        take_profit=1.1452232360839845, risk_reward_ratio=2.0, confidence=0.6,
        notes="long notes nobody reads", reference_id="EURUSD #58",
    )
    base.update(kw)
    return SimpleNamespace(**base)


class TestSignalMessage:
    def test_eurusd_is_short_and_plain(self):
        msg = format_signal_message(_signal())
        lines = msg.splitlines()
        assert lines[0] == "🟢 <b>BUY EURUSD #58</b>"
        assert "Entry 1.13973 · SL 1.13698 · TP 1.14522" in msg
        assert "Stop 27.5 pips · Target 54.9 pips (1:2.0)" in msg
        assert "Per 0.01 lot: risk $2.75 · reward $5.49" in msg
        assert "London breakout · 1H · 24 Sep 07:00 UTC" in msg
        assert len(lines) <= 5
        assert "nobody reads" not in msg and "⭐" not in msg

    def test_gold_reads_in_dollars_not_pips(self):
        msg = format_signal_message(_signal(
            symbol="XAUUSD", direction="SHORT", entry_price=4327.1, stop_loss=4351.43,
            take_profit=4278.44, strategy_name="Order Block Retest", reference_id="Gold #142",
        ))
        assert msg.splitlines()[0] == "🔴 <b>SELL Gold #142</b>"
        assert "Per 0.01 lot: risk $24.33 · reward $48.66" in msg
        assert "pips" not in msg
        assert "Order block · 1H" in msg


class TestFollowUps:
    def _close(self, **kw):
        args = dict(reference_id="Gold #142", symbol="XAUUSD", direction="SHORT",
                    strategy_name="Order Block Retest", entry_price=4327.1,
                    exit_price=4278.44, outcome="closed_tp", r_multiple=2.0)
        args.update(kw)
        return format_close_message(**args)

    def test_target_hit(self):
        msg = self._close()
        assert msg.splitlines()[0] == "✅ <b>Gold #142</b> · target hit 4278.44 · <b>+2.00R</b>"
        assert "Per 0.01 lot: +$48.66" in msg

    def test_stopped_out(self):
        msg = self._close(outcome="closed_sl", exit_price=4351.43, r_multiple=-1.0)
        assert msg.splitlines()[0] == "❌ <b>Gold #142</b> · stopped out 4351.43 · <b>-1.00R</b>"
        assert "Per 0.01 lot: -$24.33" in msg

    def test_protected_rest_closed_at_entry(self):
        msg = self._close(outcome="closed_sl", exit_price=4327.1, r_multiple=0.25,
                          stop_loss=4351.43, protected=True)
        assert msg.splitlines()[0] == "⚪ <b>Gold #142</b> · rest closed at entry 4327.10 · <b>+0.25R</b>"
        assert "Per 0.01 lot: +$6.08" in msg       # both halves: 0.25 x $24.33
        assert "STOP LOSS" not in msg

    def test_protected_then_target(self):
        msg = self._close(r_multiple=1.25, stop_loss=4351.43, protected=True)
        assert msg.splitlines()[0] == "✅ <b>Gold #142</b> · target hit 4278.44 · <b>+1.25R</b>"
        assert "half banked earlier" in msg

    def test_expiry(self):
        msg = self._close(outcome="expired", exit_price=None, r_multiple=None)
        assert msg.splitlines()[0] == "⌛ <b>Gold #142</b> · expired with no result"
        assert "lot" not in msg

    def test_eurusd_stop_in_pips(self):
        msg = self._close(reference_id="EURUSD #58", symbol="EURUSD", direction="LONG",
                          entry_price=1.1397310495376587, exit_price=1.1369849562644958,
                          outcome="closed_sl", r_multiple=-1.0)
        assert "stopped out 1.13698" in msg
        assert "Per 0.01 lot: -$2.75 (-27.5 pips)" in msg

    def test_partial_profit(self):
        msg = format_protect_message(reference_id="Gold #142", symbol="XAUUSD", entry_price=3690.5,
                                     trigger_price=3700.33, banked_r=0.25)
        assert msg.splitlines() == [
            "🛡️ <b>Gold #142</b> · half closed at +0.5R (3700.33)",
            "Stop moved to entry 3690.50 · +0.25R banked",
        ]

    def test_missing_id_still_reads(self):
        msg = self._close(reference_id=None)
        assert "<b>this signal</b>" in msg
