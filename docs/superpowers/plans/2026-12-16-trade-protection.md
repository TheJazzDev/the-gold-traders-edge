# Trade Protection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close half of every EA position at +0.5R and move the rest's stop to entry, with the backtest, paper tracker and parity check applying the same rule; validate it on M15 data and screen 8 more pairs.

**Architecture:** One pure rule module (`trading/protection.py`) decides protection from price; the backtest engine and the paper outcome tracker both call it. The server sends the rule's numbers to the EA in the poll response; the EA applies it on every tick and reports the partial close. Validation and pair screening are scripts over Dukascopy 1-minute history resampled to M15/1H.

**Tech Stack:** Python 3 (engine + FastAPI api, SQLAlchemy, pandas, pytest), MQL5 (EA, compiled with MetaEditor under the MT5 app's wine), Railway.

**Spec:** `docs/superpowers/specs/2026-12-16-trade-protection-design.md`

## Global Constraints

- Defaults: enabled = true, close fraction = 0.5, trigger = +0.5R, new stop = 0.0R (entry).
- A stop is only ever moved towards less risk. A position is never left without a stop.
- A signal's position is partially closed at most once, including across EA restarts.
- A stop move triggered on a candle applies from the next candle; SL wins when one candle touches both levels (backtest + paper tracker).
- Blended R = fraction × trigger_r + (1 − fraction) × final-leg R.
- Unreadable protection settings → the defaults above, never silently off.
- Engine tests: run from `packages/engine` as `venv/bin/python -m pytest tests -q` (never bare `pytest`: it sends real Telegram).
- Before any heavy run (full test suite, study scripts, data download) check `memory_pressure -Q | tail -1`; hold under 15% free.
- No Railway production change or push without the user's go-ahead in the session (Task 9).

## Review Focus

1. Price gaps straight through the trigger and the stop in one candle → SL wins, no partial (tests in Tasks 1, 7).
2. EA restarts between "partial closed" and "stop moved" → on restart it moves the stop and does not close again (Task 8, manual demo check).
3. Volume below 2 × min lot → stop moved only, no close; blended R is the final leg's R (Tasks 1, 8).
4. Old EA build polling a server that sends `PROTECT|…` → line ignored, orders unchanged (Task 7 test on the format; EA parser already skips unknown lines).
5. Signal opened before the switch (no `protected_at`, tracker restarted) → judged with protection from the next candle only if enabled; already-closed signals untouched (Task 6).

---

### Task 1: Protection rule core

**Files:**
- Create: `packages/engine/src/trading/protection.py`
- Test: `packages/engine/tests/test_protection.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) ProtectionRule(enabled: bool = True, close_fraction: float = 0.5, trigger_r: float = 0.5, stop_r: float = 0.0)`; `ProtectionRule.OFF` class constant = `ProtectionRule(enabled=False)`.
  - `@dataclass ProtectionState(protected: bool = False, stop_r: float = -1.0, banked_r: float = 0.0, open_fraction: float = 1.0)`
  - `favourable_r(direction: str, entry: float, risk: float, price: float) -> float`
  - `step(rule, state, direction, entry, risk, tp_r, high, low) -> Optional[float]`: process one candle after entry. Returns the blended final R if the trade closes on this candle, else None and mutates `state` (marks protected, banks `close_fraction * trigger_r`, sets `stop_r = max(stop_r, rule.stop_r)` — effective from the next call).
  - `blended_r(state, final_leg_r) -> float`

- [ ] **Step 1: Write failing tests** — `test_off_rule_matches_plain_sl_tp` (SL candle → −1.0, TP candle → tp_r); `test_trigger_banks_half_and_moves_stop_next_candle` (candle high +0.6R → None, state.protected, banked 0.25; next candle back to entry → returns 0.25); `test_stop_move_not_effective_on_trigger_candle` (one candle with high +0.6R and low −0.5R → None, not closed at 0); `test_gap_through_stop_and_trigger_sl_wins` (high +0.7R, low −1.1R → −1.0); `test_tp_after_protection` (tp_r 2 → 0.25 + 0.5×2 = 1.25); `test_short_direction_mirrors_long`; `test_stop_never_moves_back` (rule.stop_r −2 → state.stop_r stays −1).
- [ ] **Step 2:** `venv/bin/python -m pytest tests/test_protection.py -q` → FAIL (module missing).
- [ ] **Step 3:** Implement. Check order per candle: stop (`low_r <= stop_r` → return `blended_r(state, state.stop_r)`), then TP, then trigger.
- [ ] **Step 4:** Same command → PASS.
- [ ] **Step 5:** Commit `feat(trading): trade protection rule (half off at +0.5R, rest to entry)`.

### Task 2: Backtest engine + parity use the rule

**Files:**
- Modify: `packages/engine/src/backtesting/engine.py` (`Trade`, `BacktestEngine.__init__`, `check_and_close_trades`, `open_trade`)
- Modify: `packages/engine/src/backtesting/live_parity.py:46-62` (`run_on_window` gains `protection: ProtectionRule = ProtectionRule.OFF`)
- Modify: `packages/engine/src/backtesting/parity_replay.py:75-93` (R from `trade.r_multiple`)
- Test: `packages/engine/tests/test_backtesting.py`, `tests/test_parity_replay.py`

**Interfaces:**
- Consumes: Task 1 `ProtectionRule`, `ProtectionState`, `step`.
- Produces: `BacktestEngine(..., protection: ProtectionRule = ProtectionRule.OFF)`; `Trade.r_multiple: Optional[float]` (blended, set on TP/SL close; plain price R when protection is off); `Trade.protected_at: Optional[pd.Timestamp]`.

- [ ] **Step 1: Failing tests** — `test_engine_without_protection_unchanged` (existing fixture, same trades/exits as before); `test_engine_protection_blends_r` (hand-built candles: entry, +0.6R candle, return to entry → status CLOSED_SL, r_multiple 0.25, protected_at set); `test_replay_outcomes_uses_blended_r`.
- [ ] **Step 2:** Run those tests → FAIL.
- [ ] **Step 3:** Implement; with protection OFF the existing SL/TP branch is untouched (keep slippage behaviour). Status: final leg at stop → CLOSED_SL, at TP → CLOSED_TP.
- [ ] **Step 4:** `venv/bin/python -m pytest tests/test_backtesting.py tests/test_parity_replay.py tests/test_live_parity.py tests/test_weekly_parity.py -q` → PASS.
- [ ] **Step 5:** Commit `feat(backtest): optional trade protection, blended R in parity replay`.

### Task 3: M15 history from Dukascopy

**Files:**
- Create: `packages/engine/scripts/fetch_dukascopy.py`
- Test: `packages/engine/tests/test_fetch_dukascopy.py`

**Interfaces:**
- Produces: `parse_day(raw: bytes, day: date, scale: float) -> pd.DataFrame` (UTC-naive index, open/high/low/close/volume); `resample(df_1m, rule: str) -> pd.DataFrame` ('15min', '1h'); CLI `--pairs EURUSD,GBPUSD,... --start 2023-01-01 --end 2026-12-15` writing `data/processed/<pair>_15m_dukascopy.csv` and `<pair>_1h_dukascopy.csv` (gitignored, like the other CSVs).

Source: `https://datafeed.dukascopy.com/datafeed/{PAIR}/{YYYY}/{MM0}/{DD}/BID_candles_min_1.bi5` (month 0-based). LZMA-compressed, 24-byte big-endian records `>IIIIIf`: seconds from midnight, open, close, low, high, volume; price = int / scale (scale 1e3 for JPY pairs, else 1e5). Weekend days return empty files. Cache raw files under `data/raw/dukascopy/` so reruns don't re-download; retry each request 3× (first requests can return 000).

- [ ] **Step 1: Failing tests** — `test_parse_day_record_order` (pack two records with struct, lzma-compress, assert open/high/low/close mapped correctly and timestamps = day + seconds); `test_parse_day_jpy_scale`; `test_resample_15m_ohlc` (four 1-minute… 30 minutes of bars → 2 rows, high=max, low=min, open=first, close=last).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement with `requests` + `lzma` + `struct`, at most 4 concurrent downloads.
- [ ] **Step 4:** Tests PASS; then download EURUSD, GBPUSD, EURGBP, EURJPY, GBPJPY, USDCHF, USDCAD, USDJPY, AUDUSD, NZDUSD 2023-01-01..2026-12-15. Sanity: compare the 1H EURUSD file with `data/processed/eurusd_1h_2023_2026.csv` on overlapping hours — median |close diff| under 2 pips.
- [ ] **Step 5:** Commit script + tests (not the CSVs) `feat(data): fetch Dukascopy minute history, resample to M15/1H`.

### Task 4: Protection study on M15 exits

**Files:**
- Create: `packages/engine/scripts/trade_protection_study.py` (from `/private/tmp/claude-501/s/807892104563/scratchpad/mfe_study.py`)

**Interfaces:**
- Consumes: Task 1 `step`; Task 3 CSVs; `filter_tests.load/build`, `live_parity.live_gated_strategy_func/run_on_window`, `profit_expectation.COSTS`.
- Produces: `walk_on(candles: pd.DataFrame, trade, rule) -> Optional[float]`, used again in Task 5.

- [ ] **Step 1:** Entries from the live 1H setup (EURUSD/GBPUSD with `htf_trend_filter`); exits walked on the M15 candles after the 1H entry candle closes, via `step`. Rules: off, (0.5, 0.5, 0), (0.5, 0.7, 0), (0.5, 1.0, 0). Report per rule, all/test slices: n, WR, R/trade with 95% bootstrap, total R; at 0.5% risk: total %, max DD %, lowest vs start, worst day, losing weeks %, longest losing run.
- [ ] **Step 2:** Run; check the "off" rule on M15 roughly reproduces the 1H baseline (+0.30R/trade all, ±0.05).
- [ ] **Step 3:** Decide default: keep 0.5R unless 0.7R has max DD and lowest-vs-start no worse AND higher test R/trade — then report to the user before changing defaults. Write result into `docs/strategy_ledger.md` (or the existing ledger file) with date.
- [ ] **Step 4:** Commit `feat(analysis): trade protection study on M15 exits`.

### Task 5: Pair screening

**Files:**
- Create: `packages/engine/scripts/pair_screen.py`

**Interfaces:**
- Consumes: Task 3 CSVs, Task 4 `walk_on`, `tune_forex_session_strategy.split_train_test/run_backtest/passes_pf_gate`, `ForexSessionStrategy`.

- [ ] **Step 1:** For each of EURGBP, EURJPY, GBPJPY, USDCHF, USDCAD, USDJPY, AUDUSD, NZDUSD: tune ARLB on the first 70% (same search as `tune_forex_session_strategy.py`, with and without `htf_trend_filter`), freeze, replay all with live gates, exits on M15 with the chosen rule, mid costs (add per-pair spreads to a `SCREEN_COSTS` dict: majors 0.00012, JPY crosses 0.018, EURGBP 0.00015, USDCAD/USDCHF 0.00016, NZDUSD 0.00016).
- [ ] **Step 2:** Pass rule: test R/trade > 0 with 95% low > −0.05, ≥ 50 test trades (report anything 30–49 as "promising, thin"), and adding it to EURUSD+GBPUSD does not raise book max DD % or worst-day % at 0.5% risk. Print same-day overlap with the live book.
- [ ] **Step 3:** Record every pair's result in the ledger; save passing configs to `tuned_configs/<pair>_1h.json`.
- [ ] **Step 4:** Commit `feat(analysis): screen 8 FX pairs with trade protection`. Report results to the user; wiring passing pairs as paper signals is a follow-up they approve.

### Task 6: Protection settings + paper tracker

**Files:**
- Modify: `packages/engine/src/database/settings_models.py` (`DEFAULT_SETTINGS`: `trade_protection_enabled` bool true, `protection_close_fraction` float 0.5, `protection_trigger_r` float 0.5, `protection_stop_r` float 0.0; category TRADING, editable, no restart)
- Create: `packages/engine/src/trading/protection_settings.py`
- Modify: `packages/engine/src/database/models.py` (`Signal.protected_at = Column(DateTime)`; `ensure_signal_protected_column(engine)` beside `ensure_signal_reference_id_column`, called from the same init)
- Modify: `packages/engine/src/signals/outcome_tracker.py`, `src/database/signal_repository.py` (`mark_protected(signal_id, at)`; `close_open_signal(..., pnl_r: Optional[float] = None)` → when given, `pnl_pips = pnl_r * risk_pips`)
- Test: `tests/test_protection_settings.py`, `tests/test_outcome_tracker.py`, `tests/test_settings_metadata_sync.py`

**Interfaces:**
- Produces: `read_protection_rule(session) -> ProtectionRule` (defaults on any error or out-of-range value: fraction in (0,1), trigger_r in (0, 3], stop_r in [−1, trigger_r)).
- Tracker: per open signal, build `ProtectionState` from `protected_at` (protected → stop_r = rule.stop_r, banked = fraction×trigger), call `step`; on newly protected → `mark_protected`; on close → `close_open_signal(... pnl_r=blended)`. Telegram close message gets the blended R (already passed as `r_multiple`).

- [ ] **Step 1: Failing tests** — `test_read_rule_defaults_on_garbage`; `test_read_rule_from_settings`; `test_tracker_protects_then_closes_at_entry_with_positive_r` (pnl_pips = 0.25 × risk_pips, status CLOSED_SL, protected_at set); `test_tracker_restart_keeps_protection` (signal with protected_at, candle back to entry → closes at blended 0.25, no second bank); `test_tracker_rule_off_unchanged`; metadata sync test covers the 4 keys.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Ensure the API's settings metadata stays in sync (the existing sync test tells you where).
- [ ] **Step 4:** `venv/bin/python -m pytest tests -q` (check memory first) → all PASS.
- [ ] **Step 5:** Commit `feat(signals): paper tracker applies trade protection`.

### Task 7: Server side of the EA link

**Files:**
- Modify: `packages/engine/src/trading/ea_orders.py` (`format_poll_response(mode, risk, orders, rule: ProtectionRule)` adds `PROTECT|<1|0>|<fraction>|<trigger_r>|<stop_r>` after `RISK`; `record_protect(session, signal_id, lots_closed, price, new_stop, now) -> bool`, idempotent; `record_fill` accepts `risk_money: Optional[float]`)
- Modify: `packages/engine/src/database/broker_fill.py` (nullable `risk_money`, `partial_lots`, `partial_price`, `protected_at`, `protected_stop`; `ensure_broker_fill_columns(engine)` with the same check-and-ALTER pattern, called from `ensure_broker_fills_table`)
- Modify: `packages/api/src/routes/ea.py` (`FillReport.risk_money: Optional[float]`; `ProtectReport(lots_closed, price, new_stop)`; `POST /orders/{signal_id}/protect`; poll reads `read_protection_rule`)
- Modify: `packages/api/src/broker_result.py` (`r_multiple = profit / risk_money` when both set, else existing price formula); `src/models/signal.py` `BrokerFillResponse` gains `protected_at`, `partial_lots`
- Test: `packages/engine/tests/test_ea_orders.py`, `packages/api/tests/test_ea_routes.py`, `packages/api/tests/test_signal_broker_fill.py`

- [ ] **Step 1: Failing tests** — `test_poll_response_has_protect_line` (exact line `PROTECT|1|0.5|0.5|0.0`); `test_protect_line_off`; `test_record_protect_idempotent`; `test_protect_route_unknown_signal_404`; `test_broker_r_from_profit_and_risk_money` (profit 25, risk_money 100 → 0.25); `test_broker_r_falls_back_to_prices`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Engine `venv/bin/python -m pytest tests/test_ea_orders.py -q` and the API tests (run the way `packages/api/tests` are run today) → PASS.
- [ ] **Step 5:** Commit `feat(ea): send protection rule to the EA, record partial closes`.

### Task 8: EA applies the rule

**Files:**
- Create: `packages/mt5-ea/GteProtect.mqh`
- Modify: `GoldTradersEdge.mq5` (include; `OnTick` → `GteProtectAll()`; `OnTimer` also calls it; version 1.10), `GteOrders.mqh` (`GteHandlePoll` parses `PROTECT`, saves to globals `GTE_cfg_on/frac/trig/stop`; `GteRemember` also stores `risk` = |entry − stop| and `riskm` = money at risk via `OrderCalcProfit` at the stop), `GteState.mqh` (`GteForget` also clears `risk`, `riskm`, `prot`, `prep`), `GteReports.mqh` (fill JSON adds `risk_money`; send `/protect` report until answered, flag `prep`), `README.md`.

Rule values: from the `GTE_cfg_*` globals; if none were ever saved, on / 0.5 / 0.5 / 0.0.

Algorithm (`GteProtectAll`), per tracked signal whose position is open and `prot` not set, rule on:
1. `move = isBuy ? bid − open : open − ask`; continue unless `move >= trig × risk`.
2. `GteSet("prot", id, now)` **before** acting.
3. `closeLots = floor(volume × frac / step) × step`; if `closeLots >= minLot` and `volume − closeLots >= minLot` → `PositionClosePartial(ticket, closeLots)`.
4. `newStop = open ± stop_r × risk` (normalised); only if it is less risk than the current SL and at least `SYMBOL_TRADE_STOPS_LEVEL` from price → `PositionModify(ticket, newStop, tp)`; else retry on later ticks while `prot` is set and SL not yet moved (state `pstop` = target stop).
5. On restart with `prot` set: never close again; only finish step 4.

- [ ] **Step 1:** Compile with MetaEditor (same command as in `packages/mt5-ea/README.md`) → 0 errors, 0 warnings.
- [ ] **Step 2: Demo check against a local API** (as done on 2026-11-20): set `protection_trigger_r` to 0.05 locally, feed one EURUSD test signal, confirm in the Journal: half closed, SL moved to entry, `/protect` reported, `broker_fills` row has partial lots and protected_at. Restart the EA mid-way once: no second partial close.
- [ ] **Step 3:** Commit `feat(ea): close half at +0.5R and move the stop to entry`.

### Task 9: Ship

- [ ] **Step 1:** Full engine test suite + API tests green; `memory_pressure` checked first.
- [ ] **Step 2:** Ask the user before: pushing to `main` (Railway auto-deploys), redeploying the `mt5-terminal` service with the new EA build (`packages/mt5-terminal/deploy.sh`), and confirming settings on prod.
- [ ] **Step 3:** After deploy: `GET /v1/ea/status` shows the terminal polling; poll response contains `PROTECT|1|0.5|0.5|0.0`; `GET /v1/settings` lists the 4 keys.
- [ ] **Step 4:** Update memory: what was deployed, commit, and that demo results are judged from the deploy date for two weeks before the funded account.
