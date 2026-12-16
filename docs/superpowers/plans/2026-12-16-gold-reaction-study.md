# Gold Reaction Study Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure which of 22 fixed levels and events gold reacts to on M1/M5, after costs and against fake levels.

**Architecture:** Read MT5's own M1 history files straight from disk (no terminal is opened), convert to UTC, build levels from closed candles only, find touches and entries, score each against fake versions of itself. A package of small modules under `src/research/scalping/`, two thin scripts on top.

**Tech Stack:** Python 3.11, pandas, numpy, pytest (the main checkout's `packages/engine/venv`). No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-16-gold-scalping-design.md`. This plan covers Part 1 only.

**Execution:** native, in this session (user: "proceed with everything").

## Global Constraints

- Branch `feat/gold-scalping`, worktree `the-gold-traders-edge-scalping`. No push.
- Never open MT5, call the live API, or change `packages/mt5-ea`, `packages/mt5-terminal` or live settings.
- Explore 2020-2024. 2025-01-01 onward is sealed: loading it needs an explicit `unseal=True`.
- 1 unit = mean M5 range over the previous 288 closed M5 candles.
- Trend: last closed M15 close above EMA50 and EMA50 above its value 4 candles earlier (mirror for down).
- Touch 0.1 unit; re-arm 1 unit away; entry within 5 M1 candles; barriers 0.6 unit; 10 minutes; a candle touching both is a loss.
- Costs per round trip: low = recorded spread; mid = max(spread, $0.30) + $0.20; high = $1.00.
- Forward rule: FDR 10%, mid-cost mean above 0, at least 300 trades, 4 of 5 years positive, at most 3.
- The 22 candidates and these values are not changed after the first result.
- Tests: `venv/bin/python -m pytest tests/research -q`. Never bare `pytest`.

## Review Focus

- A level or trend using a candle that has not closed: results must not change when future candles are removed (Task 2).
- Daylight-saving weeks when the US and Europe differ: 18:00 New York must map to 01:00 server time (Task 1).
- Missing minutes and weekends: a trade must not use a candle past its time limit because rows are missing (Task 3).
- A truncated or foreign history file: stop with a clear error, not a short dataset (Task 1).
- A fake level landing on the real one: must be rejected (Task 4).

### Task 1: Gold history in UTC

**Files:** Create `src/research/scalping/{hcc,clock,history}.py`; test `tests/research/test_history.py`; ignore `packages/engine/data/raw/mt5/`.

**Interfaces (produces):**
- `read_hcc(path) -> DataFrame` indexed by server time: open, high, low, close, tick_volume, spread (dollars)
- `server_to_utc(index) -> DatetimeIndex` (server = New York + 7 h, naive UTC out)
- `load_gold(source='hfm', unseal=False) -> DataFrame`; `quality(df) -> DataFrame` per month

- [ ] Tests: a small synthetic file round-trips; a truncated file raises `ValueError`; 01:00 server is 23:00 UTC in January, 22:00 in July, and 22:00 on 2024-03-20 (US already on summer time, Europe not); sealed rows are absent unless `unseal=True`
- [ ] Run, see them fail; implement; run, see them pass
- [ ] Copy the files, print the quality table. Confirm the daily break sits at 00:00-01:00 server time in every month; if not, fix the clock rule before going on
- [ ] Commit

### Task 2: Units, trend, swings and levels

**Files:** Create `indicators.py`, `levels.py`, `candidates.py`; test `test_levels.py`.

**Interfaces (produces):**
- `Market` dataclass: M1 arrays plus `unit`, `trend` (+1/0/-1) per M1 candle
- `build_levels(market) -> dict[str, Candidate]`; `Candidate(name, kind, level)` with kind in `level | sweep | open`, 22 entries. `level[i]` is the price known at the open of candle i, on the pullback side for the trend, NaN when none
- Fib legs under 1 unit are ignored

- [ ] Tests: 22 names; every array unchanged on `[:n]` when candles after n are dropped; a swing appears only after 5 later closes; fib 50 of a 100 to 110 leg is 105; previous-day high uses the 18:00 New York day
- [ ] Fail, implement, pass, commit

### Task 3: Entries and outcomes

**Files:** Create `entries.py`, `outcomes.py`, `costs.py`; test `test_outcomes.py`.

**Interfaces (produces):**
- `find_entries(market, candidate) -> int array` of M1 entry positions
- `score(market, entries) -> DataFrame`: time, side, unit, gross (dollars), result (`win|loss|time`), minutes, both_hit, spread
- `net(scored, level) -> Series` in units, level in `low|mid|high`

- [ ] Tests: touch then reclaim enters at the next open; no second entry until 1 unit away; both barriers in one candle is a loss; a gap in minutes ends the trade at the last price inside the limit; cost values 0.25 spread gives mid 0.50 and high 1.00
- [ ] Fail, implement, pass, commit

### Task 4: Fakes and statistics

**Files:** Create `fakes.py`, `stats.py`; test `test_stats.py`.

**Interfaces (produces):**
- `fake_candidates(market, candidate, n=10, seed) -> list[Candidate]`: level moved 1-3 units, one draw per day, never within 0.3 unit of the real one
- `matched_controls(market, entries, n=10, seed) -> int array` for opens
- `compare(real, fake) -> dict` day-resampled difference, interval, one-sided p; `fdr(pvalues, q=0.10) -> bool array`

- [ ] Tests: fakes keep their distance; pure-noise prices give p spread out, not clustered near 0; a planted bounce at a known level is detected; `fdr` matches a hand-worked example
- [ ] Fail, implement, pass, commit

### Task 5: Run the exploration

**Files:** Create `scripts/scalp_reactions.py`, `report.py`.

- [ ] Run on HFM 2020-2024 (check free memory first). Save the table under `docs/superpowers/`
- [ ] Repeat on FundedNext 2021-2024 as the second-broker check
- [ ] Apply the forward rule exactly as written. None pass: go to Task 7
- [ ] Commit

### Task 6: Exits and the one-time final check (only if something goes forward)

**Files:** Create `exits.py`, `book.py`, `scripts/scalp_final_check.py`; tests for both exit plans, daily stop, 10-trade cap, 3-loss pause.

- [ ] Choose Quick or Runner per candidate on 2020-2024
- [ ] Commit the frozen choice before unsealing
- [ ] Run once on 2025-01-01 to 2026-11-20 and judge by the spec's pass list

### Task 7: Verdict

- [ ] Strategy-ledger entry, plain-language result to the user, whole-branch review
