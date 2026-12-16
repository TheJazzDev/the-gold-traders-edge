"""Tests for the trade protection rule (half off at +0.5R, rest to entry)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from trading.protection import ProtectionRule, ProtectionState, blended_r, favourable_r, step

ENTRY = 100.0
RISK = 10.0  # 1R = 10 price units
TP_R = 2.0
RULE = ProtectionRule()


def long_candle(state, rule, high_r, low_r):
    return step(rule, state, 'LONG', ENTRY, RISK, TP_R, high=ENTRY + high_r * RISK, low=ENTRY + low_r * RISK)


def test_favourable_r_long_and_short():
    assert favourable_r('LONG', ENTRY, RISK, 105.0) == pytest.approx(0.5)
    assert favourable_r('SHORT', ENTRY, RISK, 105.0) == pytest.approx(-0.5)


def test_off_rule_matches_plain_sl_tp():
    assert long_candle(ProtectionState(), ProtectionRule.OFF, 0.9, -1.0) == pytest.approx(-1.0)
    assert long_candle(ProtectionState(), ProtectionRule.OFF, 2.0, -0.5) == pytest.approx(2.0)
    state = ProtectionState()
    assert long_candle(state, ProtectionRule.OFF, 0.9, -0.5) is None
    assert not state.protected


def test_trigger_banks_half_and_moves_stop_next_candle():
    state = ProtectionState()
    assert long_candle(state, RULE, 0.6, 0.1) is None
    assert state.protected
    assert state.banked_r == pytest.approx(0.25)
    assert state.open_fraction == pytest.approx(0.5)
    assert state.stop_r == pytest.approx(0.0)
    assert long_candle(state, RULE, 0.3, -0.1) == pytest.approx(0.25)


def test_stop_move_not_effective_on_trigger_candle():
    state = ProtectionState()
    assert long_candle(state, RULE, 0.6, -0.5) is None
    assert state.protected


def test_gap_through_stop_and_trigger_sl_wins():
    state = ProtectionState()
    assert long_candle(state, RULE, 0.7, -1.1) == pytest.approx(-1.0)
    assert not state.protected


def test_tp_after_protection():
    state = ProtectionState()
    long_candle(state, RULE, 0.6, 0.2)
    assert long_candle(state, RULE, 2.1, 0.5) == pytest.approx(0.25 + 0.5 * 2.0)


def test_short_direction_mirrors_long():
    state = ProtectionState()
    # short: favourable is down. Low at -0.6R in price = +0.6R for the trade.
    assert step(RULE, state, 'SHORT', ENTRY, RISK, TP_R, high=ENTRY - 0.1 * RISK, low=ENTRY - 0.6 * RISK) is None
    assert state.protected
    assert step(RULE, state, 'SHORT', ENTRY, RISK, TP_R, high=ENTRY + 0.1 * RISK, low=ENTRY - 0.2 * RISK) \
        == pytest.approx(0.25)


def test_stop_never_moves_back():
    rule = ProtectionRule(stop_r=-2.0)
    state = ProtectionState()
    long_candle(state, rule, 0.6, 0.0)
    assert state.stop_r == pytest.approx(-1.0)


def test_blended_r_unprotected_is_final_leg():
    assert blended_r(ProtectionState(), -1.0) == pytest.approx(-1.0)


def test_protected_trade_ignores_trigger_again():
    state = ProtectionState()
    long_candle(state, RULE, 0.6, 0.1)
    long_candle(state, RULE, 0.8, 0.1)
    assert state.banked_r == pytest.approx(0.25)


def test_tp_on_the_trigger_candle_banks_half_first():
    # price crosses +0.5R on its way to TP, so the EA always banks half first
    assert long_candle(ProtectionState(), RULE, 2.5, 0.1) == pytest.approx(0.25 + 0.5 * 2.0)


def test_tp_on_first_candle_with_rule_off_is_full_tp():
    assert long_candle(ProtectionState(), ProtectionRule.OFF, 2.5, 0.1) == pytest.approx(2.0)
