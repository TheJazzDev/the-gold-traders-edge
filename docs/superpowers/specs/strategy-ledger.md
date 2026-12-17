# Gold Strategy Ledger

Persistent record of every trading hypothesis tried for XAUUSD, so a future
"has this been tested?" question has a real, honest answer instead of
needing to be re-derived or re-tested blind. Updated as strategies are
tried — nothing gets removed from *this document*, only appended to.

**Format per entry:** hypothesis, source, what was tested, result, verdict.

**2026-09-08:** every ruled-out rule below (5 legacy + 3 new hypotheses)
was deleted from `GoldStrategy` itself, along with any helper/dataclass
only they used — see commit `ba6fba7`. `gold_strategy.py` now implements
only `order_block_retest`. This document is the only remaining record of
what each deleted rule did and why it failed — that's the point of it.

**2026-09-09:** scope widened beyond gold. Order Block Retest doesn't
transfer to other instruments (see "Tried and ruled out — other
instruments" below), so rather than keep porting a gold-native strategy
elsewhere, work moved to hypotheses native to other instruments — see
"Other instruments" below.

---

## Other instruments

### GBPUSD / EURUSD: Asian Range London Breakout — validated, live but disabled
- **Source:** new hypothesis (2026-09-09), see
  `docs/superpowers/specs/2026-09-09-gbpusd-asian-range-breakout-design.md`.
- **Hypothesis:** GBP liquidity concentrates in the London session — price
  consolidates during the quiet Asian session (00:00-07:00 UTC) and breaks
  out at London open (07:00 UTC). A real, causally-grounded forex pattern,
  structurally distinct from every gold rule (session regime-change, not
  zone-retest/fib-level).
- **Validated via real 70/30 train/test split, no parameter sweep**
  (deliberately — see the methodology note below): GBPUSD test PF 1.58
  (47 trades), EURUSD test PF 1.18 (50 trades), both robust across 5
  parameter variations (GBPUSD 1.25-1.76, EURUSD 1.02-1.64 — not a
  knife-edge result). EURUSD weaker than GBPUSD, consistent with GBP being
  more concentrated in the London session — the result is shaped the way
  the mechanism predicts, not noise.
- **Implemented** as a new `ForexSessionStrategy` class (not a
  `GoldStrategy` rule — a genuinely different instrument gets its own
  module), with full test coverage. Formal validation via
  `tune_forex_session_strategy.py` confirms: GBPUSD ENABLED, EURUSD
  ENABLED (`tuned_configs/gbpusd_1h.json`, `tuned_configs/eurusd_1h.json`).
- **Verdict:** ✅ Validated on both pairs. **Wired into the live
  multi-timeframe service as of 2026-09-09** (see
  docs/superpowers/specs/2026-09-09-gbpusd-eurusd-worker-wiring-design.md)
  — both workers run live in production (real data feed, heartbeat,
  restart-protection) with their rule disabled (`enabled_forex_symbols`
  empty by default). **Actually enabling either symbol's signals is a
  separate, later decision** requiring the user's explicit go-ahead, same
  convention as every GoldStrategy rule.

---

## Operational incidents (not strategy hypotheses, but recorded here for the same reason)

### 2026-09-08: worker restart re-signaled on an already-processed candle

Three near-identical Order Block Retest signals fired for what should have
been one setup: `OBR-0908-01` (16:00 candle, legitimate — the same bearish
order block zone was independently retested 2 hours apart, which the
strategy has no memory to suppress by design) and `OBR-0908-02`/`03`/`04`
(all nominally the "18:00" candle, ~3-20 min apart).

**Root cause:** a deploy restarts the worker process. `RealtimeSignalGenerator.start()`'s
loop evaluates the current candle *immediately* on entry, before any
candle-close wait, and had no memory across restarts of which candle it
last processed. Since Yahoo Finance's 1H gold bar isn't guaranteed
finalized the moment it's fetched (own docstring: "~15-20 minute delay...
not true real-time"), each restart re-fetched the still-forming "18:00"
bar with a slightly different close price, producing near-duplicate but
not identical entry/SL/TP. `SignalDeduplicator`'s dedup hashes on exact
(cent-rounded) entry/SL/TP, so it never caught this — it was designed for
identical-price duplicates, not "same setup, price drifted because the
candle wasn't really closed."

**Compounding factor:** two follow-up deploys (fixing this bug, then
adding a DELETE endpoint to clean up the duplicates) landed before the fix
had a chance to record its first baseline, causing one more duplicate
(`OBR-0908-04`) via the exact same mechanism the fix was meant to close.

**Fix (commit `cf404d8`):** `RealtimeSignalGenerator.run_once()` now takes
`last_processed_candle_getter`/`setter`; `TimeframeWorker` persists the
last-processed candle timestamp per timeframe in the settings table
(`last_processed_candle_by_timeframe`), so a restart — however soon after
the previous evaluation — always skips a candle it already processed.
Verified live: the setting correctly advanced past 18:00 to 20:00 with no
further duplicates once the fix was deployed.

**Cleanup:** signals `OBR-0908-02`, `03`, `04` were deleted (via new
`DELETE /v1/signals/{id}`, commit `ff2e22c`) as genuine duplicates, at the
user's request. `OBR-0908-01` was kept — it's a real, independent
detection.

---

## 2026-09-25: live-parity gates after the 7-stop-loss week (B1-B5)

**Trigger:** 7 of 9 resolved signals stopped out between 2026-09-23 and 09-25
(see `docs/superpowers/2026-09-25-weekly-signal-review.md`). 6 of the 7 were
*stacked* signals, published while another same-symbol signal was still open.
They weren't counter-trend: every losing gold short was with the daily and 4H
trend.

**Method:** `packages/engine/scripts/validate_signal_gates.py`. It uses a
chronological 70/30 split. Gold data: `xauusd_1h_2024_2026.csv`, test from
2026-01-16. Forex data: `*_1h_2023_2026.csv`, test from 2025-11-05. Configs are
fixed (gold: committed `tuned_configs/1h.json`; forex: committed defaults), so
nothing is swept. The variants and the pass rule were chosen before any results
were seen. The pass rule for B3/B4: test PF improves *and* ≥ ~50 test trades.

- "Live gates" means R:R ≥ 1.5, confidence ≥ 0.60 and one open trade.
- The test slice is scored with the preceding candles as warm-up history, but no
  trade opens before the slice starts.
- The "legacy" row reproduces the old tuner exactly (gold 114 trades / PF 1.16;
  EURUSD 50 / 1.18; GBPUSD 47 / 1.58), which checks the harness.

### XAUUSD — Order Block Retest

| Variant | Test PF | Test trades | Test WR | Test net % | Test max losing streak | Train PF (trades) |
|---|---|---|---|---|---|---|
| Legacy tuner method (no confidence gate) | 1.16 | 114 | 37.7% | +28.7% | 8 | 1.03 (319) |
| **Before**: what live ran (live gates, no cooldown) | 1.48 | 140 | 43.6% | +121.8% | 8 | 1.00 (270) |
| **B1 + B2** (re-entry cooldown 20) — shipped | **1.57** | **83** | 44.6% | +68.5% | **6** | 1.17 (164) |
| B1 + B2, `detect_trend` taken literally as lookback=30 | 1.37 | 81 | 42.0% | +46.8% | 7 | 1.07 (126) |
| **B1 + B2 + B3** (1H EMA200 trend gate) | 1.33 | 59 | 40.7% | +26.4% | 9 | 1.22 (100) |
| B1 + B2 + B3, with the literal lookback=30 | 1.17 | 53 | 37.7% | +12.5% | 9 | 1.09 (75) |

(B1, one open trade per symbol, isn't a separate row: every backtest has always
run with `max_open_trades=1`. B1 makes live match that.)

- **B1 — ✅ shipped.** It's a parity fix and can't be measured separately in a
  backtest. On this week's real signals it would have turned −2.0R into 0.0R on
  gold (simulated counterfactual in the weekly review).
- **B2 — ✅ PASS, shipped on by default** (`reentry_cooldown_candles=20`). PF
  improves on *both* slices (train 1.00 → 1.17, test 1.48 → 1.57) and the max
  losing streak drops from 8 to 6. The costs: trade count falls 41% (140 → 83),
  and so does test net % (+121.8% → +68.5%), because the strategy stands aside in
  choppy ranges. That's a risk-for-return trade-off, not a free improvement.
  Definition: a zone stops out when a later candle trades through the stop OBR
  would use (edge ± 0.3 × ATR). Any overlapping same-type zone is then skipped
  for 20 candles after the *latest* stop-out.
- **`detect_trend` lookback bug — API fixed, OBR behaviour kept.**
  `detect_trend(lookback=N)` now only looks at the last N candles. Taking OBR's
  `lookback=30` literally **failed** (test PF 1.57 → 1.37, train 1.17 → 1.07), so
  OBR now passes its whole frame. That reproduces the validated behaviour exactly
  (the `b1_b2_shipped` variant is identical to `b1_b2`).
- **B3 — ❌ FAIL, not enabled** (`htf_trend_filter=False`). Test PF falls from
  1.57 to 1.33 on 59 trades. It *improved* train (1.17 → 1.22), which is the
  classic sign of a filter that doesn't generalise. It also wasn't the mechanism
  this week: the losing shorts were all with the trend.

### EURUSD / GBPUSD — Asian Range London Breakout

| Variant | Symbol | Test PF | Test trades | Test WR | Test net % | Test max losing streak | Train PF (trades) |
|---|---|---|---|---|---|---|---|
| Before (live gates) | EURUSD | 1.18 | 50 | 38.0% | +12.6% | 7 | 1.29 (121) |
| **+ B4** (1H EMA200 trend gate) | EURUSD | 1.98 | **27** | 51.9% | +33.2% | 3 | 1.49 (62) |
| Before (live gates) | GBPUSD | 1.58 | 47 | 44.7% | +34.8% | 4 | 1.10 (128) |
| **+ B4** | GBPUSD | 2.43 | **29** | 55.2% | +44.0% | 4 | 1.23 (73) |

(Live gates change nothing for ARLB: confidence is always 0.60, and the "before"
rows equal the legacy tuner rows.)

- **B4 — ❌ FAIL on sample size, not enabled.** PF improves on both pairs and
  both slices, which is encouraging. But the test counts, 27 and 29, are far below
  the ~50-trade bar, and at that size PF 2.0 vs 1.2 is within noise. Revisit once
  about 1 more year of data doubles the test slice. Don't enable it on this
  evidence.

### B5 — tuner parity

`backtesting/live_parity.py` is now used by both tuners: the confidence gate,
one open trade, the test slice with warm-up history, and the max losing streak.
One consequence: **the 37.7% win rate / PF 1.16 quoted for OBR since August was
measured on a different trade population from the live one.** The live-equivalent
figures are 43.6% / PF 1.48 before the fixes, and 44.6% / PF 1.57 after B1+B2.
`tuned_configs/1h.json` has **not** been regenerated. Its shared config is
unchanged, and it still reports the old numbers. Re-run `tune_strategy.py
--data ... --timeframe 1h` to refresh them.

---

## 2026-10-02 — live vs backtest replay of the live period

Live from 09-04 to 10-02 was 4W/13L, **−5R**. A replay of the same period
(same Yahoo feed, live configs, live gates) scored 7W/9L, **+5R**. The 10R
gap was plumbing, not strategy:

| Cause | Effect | Status |
|---|---|---|
| 09-11 → 09-23 outage | Live missed 5 trades the replay took (+7R) | fixed earlier (bc9fadb) |
| Stacked gold shorts 09-23/24 | 7 live shorts into one move, about −2R vs replay | fixed by B1 (09-25) |
| Yahoo GC=F runs ~11 min late (FX < 1 min) | Live gold candles were missing their last ~10 min. Four live gold signals don't fire on complete candles, and entries were off by up to ~20 pts | **fixed**: per-ticker publish delay, gold evaluates at :15 |
| Expiry counted wall-clock hours | ARLB-0925-01 cancelled on Sunday night after ~16 market hours, TP hit Monday. The freed slot took ARLB-0928-01 (SL): −1R vs +2R | **fixed**: expiry counts market hours (Fri 21:00 → Sun 21:00 UTC excluded), and the backtest now models the same expiry |

FX signals reproduce exactly. Since the 09-25 deploy, live matches the replay
except for the expiry knock-on.

Even with clean plumbing the evidence for an edge is thin: replay gold OBR was
−1R over 7 trades and FX ARLB +6R over 9. Neither number means much at that size.

**Open:** the FX tuned configs have no `expiry_hours`, so they fall back to 48.
With the backtest now modelling expiry, EURUSD 09-14 expires before reaching
its TP. ARLB was validated with no expiry, so the 48h value itself is
unvalidated. It needs a train/test run before it changes.

The weekly Telegram report now has a "Backtest parity" section listing every
trade where live and the replay disagree. `scripts/live_parity_replay.py
--days N` runs the same check for any window.

---

## 2026-10-19 — USD-exposure gate for ARLB (ruled out) and the 48h expiry

**Why:** EURUSD and GBPUSD ARLB fired together in the same direction on 10-06
and 10-13, and all four legs hit SL. Live ARLB stood at 1W/8L, −6R. See
`docs/superpowers/2026-10-16-weekly-signal-review.md`.

**Tested:** `packages/engine/scripts/validate_usd_exposure_gate.py`. It uses the
committed configs, live gates and live's 48h expiry on a 70/30 split. Both
variants were fixed before the test slice was scored:
`drop_gbp` (skip GBPUSD when both enter on the same candle in the same
direction; EURUSD kept for its better *train* PF) and `half_size` (0.5R per leg
when they co-fire). Ship rule: net R / max drawdown beats `independent` on
both slices.

| Slice | independent | drop_gbp | half_size |
|---|---|---|---|
| train (224 trades) | −5R, DD 27R, ratio −0.19 | +2R, DD 17R, ratio 0.12 | −1.5R, DD 21R, ratio −0.07 |
| test (80 trades) | +7R, DD 10R, ratio 0.70 | +5R, DD 8R, ratio 0.62 | 0R, DD 9R, ratio 0.00 |

**Verdict:** ❌ both fail on test. Don't build either.

The correlation is real, though. About 44% of GBPUSD trades co-fire with
EURUSD, and those pairs had the same outcome 49/50 times on train and 15/17 on
test. A co-fired day is one 2R dollar bet. It just isn't a worse bet than the
rest.

**Bigger finding: live's 48h expiry is what removes ARLB's validated edge.** ARLB was validated with no expiry. With no
expiry this backtest reproduces those numbers exactly. With live's 48h it
doesn't come close:

| Pair | Slice | No expiry (validated) | 48h (live) |
|---|---|---|---|
| EURUSD | train | 121 tr, +26R, PF 1.36 | 107 tr, +7R, PF 1.10 |
| EURUSD | test | 50 tr, +7R, PF 1.23 | 42 tr, −3R, PF 0.90 |
| GBPUSD | train | 128 tr, +10R, PF 1.12 | 117 tr, −12R, PF 0.85 |
| GBPUSD | test | 47 tr, +16R, PF 1.62 | 38 tr, +10R, PF 1.45 |

About a third of validated ARLB trades (EURUSD 17/50, GBPUSD 15/47 on test)
take longer than 48h to resolve. They're disproportionately winners, since
the 2R target is the slow side. Gold doesn't have this problem: its tuner sets
`expiry_hours` from the 95th percentile of test durations (143h), but the FX
tuner never writes one.

**Fixed and deployed 2026-10-19 (`5bd617d`):** the FX tuned configs now carry
`expiry_hours: null`, which live's outcome tracker reads as "never expire". Judge
live ARLB only from 2026-10-19 on.

**Gold parity mismatches are data revisions, not logic.** The 10-05 04:00 live-only short
was first put down to B1 ordering. It isn't: the engine closes trades before
evaluating each candle, as live does (now tested). Yahoo revised GC=F candles
after live read them. Live's SL implies ATR 17.195 against 17.329 on today's
data, and on the revised data the B2 cooldown blocks the zone live traded.
Expect a few gold mismatches like this. They aren't parity bugs.

---

## 2026-10-24 — ARLB stop rule, and logging live's candles

**Why:** live ARLB reached 1W/11L (−9R) after 10-19 to 10-23 went 0W/3L.
FX live and the backtest replay still match trade for trade
(`live_parity_replay.py --days 14`), so these are the strategy's own losses.

**Is that outside the backtest's range? No.** Both pairs were run together
on the committed CSVs plus fresh Yahoo data, with live gates and no expiry:
361 trades, WR 38.8%, +59R.

- 4.3% of 12-trade windows had one win or fewer. The worst were Feb 2024
  (a 16-loss streak) and Aug–Sep 2025, and both recovered.
- The backtest's own current streak is 7 losses (the test slice's worst is
  8). Live's streak since its last TP (10-01) is also 7.
- Live looks worse than the backtest overall because it missed 4 of the
  first 5 post-tune winners to the 09-11→09-23 outage and the old 48h expiry.

**Stop rule, fixed now before more results arrive.** Count live ARLB trades
from both pairs together, in exit order, TP/SL only. Pause ARLB (remove both
pairs from `enabled_forex_symbols`) if any of these happen:

| Trigger | Threshold | Backtest history (361 trades) | Now |
|---|---|---|---|
| Losing streak | 12 in a row | reached once (the 16 in Feb 2024) | 7 |
| Drawdown from live peak | more than 19R | max ever 19R | 9R |
| First 30 trades from 2026-10-19 | net below −9R | 5th percentile of 30-trade windows | 3 trades, −3R |

Pausing means re-checking, not abandoning. Re-run the parity replay over
the losing stretch first. If the backtest did better than live, look for a
live bug. If it lost the same way, keep ARLB off until a fresh 70/30
validation on the extended data passes.

**Gold mismatches, corrected.** The 10-19 entry put them down to Yahoo
revising candles. Closes always match, but highs, lows and ATR move.
OBR-1015-01 reproduced on 10-19's data and not on 10-24's, so Yahoo
changed that day's history at least twice. 10-23 11:00 is a 0.1-point
knife edge on the high. Live's input wasn't kept, so neither can be proven.
From 2026-10-24, every worker logs the full frame it evaluated (a
`CANDLES {...}` line, `signals/candle_log.py`), and
`scripts/replay_logged_candles.py` re-runs the strategy on that input next to
today's Yahoo data and lists the revised candles. If revisions keep costing
gold trades, the fix is a steadier gold data source than GC=F.

---

## 2026-11-06 — Gold stop rule

**Why:** gold is 6W/19L, −7R across all live trades, and 3W/10L, −4R since the
parity fix (2026-10-03). Today's replay of that period is 3W/9L, −3R, so data
problems no longer explain it. ARLB has had a stop rule since 10-24; gold had none.

**Is that outside the backtest's range? Not yet.** The live OBR config was run
with live gates and the 143-market-hour expiry on the committed CSV plus fresh
Yahoo data (`scripts/gold_stop_rule_stats.py`, nothing swept): 265 trades, WR
38.5%, +41R. Train is 160 trades, +20R. Test plus fresh data is 105 trades, +21R.

- A 13-trade window at −4R or worse: 14% of windows.
- A 25-trade window at −7R or worse: 8.7% of windows.
- At 2R, gold needs a win rate of about 33% to break even. Live's 24% is below
  that, on only 25 trades.

**Stop rule, set the same way as ARLB's.** Count live gold trades in exit order,
TP/SL only. Pause gold (remove `order_block_retest` from `enabled_strategies`) if
any of these happen:

| Trigger | Threshold | Backtest history (265 trades) | Now |
|---|---|---|---|
| Losing streak | 9 in a row | never; worst is 8, reached twice | 2 |
| Drawdown from live peak | more than 16R | max ever 16R (train; test max 7R) | 10R |
| First 30 trades from 2026-10-03 | net below −9R | 5th percentile of 30-trade windows | 13 trades, −4R |

**This rule was set after seeing the losses.** Gold is already 13 trades into the
30-trade count, and 10R into the drawdown. The start date is the parity fix
because that's when live began matching the backtest. It wasn't chosen to flatter
the result: the losses since then all count.

Pausing means re-checking, not abandoning, as with ARLB. Re-run the parity replay
over the losing stretch. If the backtest did better than live, look for a live bug.
If it lost the same way, keep gold off until a fresh 70/30 validation on the
extended data passes.

---

## 2026-11-06 — ARLB on USDJPY and AUDUSD

`packages/engine/scripts/new_pair_test.py`. ARLB with EURUSD's exact config and
live's gates, nothing tuned, pairs chosen before any result. Yahoo 1h from
2024-01-22; test means entries after 2025-11-05. Mid costs: USDJPY 1.6 pips,
AUDUSD 1.4 pips. Pass rule, set before the run: test net above 0, under 30% of
trades sharing a day and USD direction with EURUSD or GBPUSD, and a higher book
net R / max drawdown.

| Pair | Train | Test | Overlap | Book ratio (test, live 4.10) | Verdict |
|---|---|---|---|---|---|
| USDJPY | 62 tr, +20.8R | 31 tr, +13.0R | 23% | 4.77 | ✅ passes |
| AUDUSD | 60 tr, −5.6R | 42 tr, −5.1R | 60% | 2.79 | ❌ fails all three |

USDJPY across all 93 trades: +33.8R, +0.36R/trade (95% +0.07..+0.66), PF 1.66.
Every half year was positive, and it stays +23.8R without its best 5 trades.
All 8 parameter variations stayed profitable (PF 1.28–1.88). Longs +23.6R,
shorts +10.2R. Rough swap charge leaves +31.6R. Weekly correlation with EURUSD
0.04, GBPUSD −0.09, gold −0.15. A 1-year simulation of the test slice moves
from +0.84R/wk, p95 drawdown 23R, to +1.08R/wk, 17.8R.

**Open doubts:** 31 test trades is under the usual ~50 bar, although no trade
was fitted to USDJPY. The hypothesis is a quiet Asian session, and Tokyo is
active then, so the result has no clear mechanism. USDJPY has sudden 2-3% hourly
spikes, one of which hit a stop on 2024-07-11, and fills assume stops execute at
their level, so a gap would lose more than 1R. Trades are held a median 55h.

**Verdict:** ✅ candidate. Added 2026-11-06 as signals only: the worker's
`orders_enabled=False` keeps it off the broker whatever the switches say.
Lot sizing, margin and Telegram P&L now convert yen to dollars. Move it to
orders only after the demo path is proven and it has a live record.
`tuned_configs/usdjpy_1h.json` uses the tuner's own 70/30 split, so its PFs
(train 1.82, test 1.33 on 27 trades) differ from the table above.

---

## 2026-11-30 — Per-condition breakdown and three filter tests

**Method.** `scripts/rule_breakdown.py` replays the live workers (live gates,
expiry, CSV + fresh Yahoo, mid costs) and tags every trade with its entry
conditions: session, weekday, direction, 200-EMA trend, zone age/width/depth,
stop size, volatility; for ARLB also the Asian range and breakout size. Each
split is shown for train and out-of-sample separately. About 30 splits were
checked, so one or two "consistent" ones are expected by chance. Most
splits flipped between the halves (e.g. gold Mondays +0.73R/t train,
−0.10R/t test). Three leads were then tested properly with
`scripts/filter_tests.py` (same start candle for all variants).

| Variant | Train n, PF, R/t | Test n, PF, R/t | Verdict |
|---|---|---|---|
| Gold baseline | 160, 1.14, +0.09 | 114, 1.32, +0.19 | |
| Gold, skip New York hours (candle open 12–20 UTC) | 134, 1.53, +0.31 | 98, 1.29, +0.18 | ❌ train only |
| Gold, confidence cutoff 0.55 (no bonus needed) | 232, 1.31, +0.19 | 158, 1.13, +0.08 | ❌ train only |
| ARLB EUR+GBP baseline | 234, 1.14, +0.09 | 123, 1.36, +0.22 | |
| ARLB EUR+GBP + B4 (1H EMA200 trend gate) | 135, 1.28, +0.18 | 72, 2.20, +0.58 | ✅ passes on combined book |

- **Gold filters — ❌ FAIL.** Both improve train and not test, the same
  pattern as B3. Live gold also disagrees with the New York idea (New York
  hours +1R in 11 trades, other hours −1R in 13).
- **B4 — ✅ passes the 2026-09-25 bar on the combined book** (test PF
  1.36 → 2.20 on 72 test trades, 95% CI of R/t +0.24..+0.91 vs
  −0.03..+0.49). It improves both pairs in both slices (EURUSD test PF
  1.15 → 2.09, GBPUSD 1.62 → 2.32, 36 test trades each, still under 50 per
  pair). Removed trades: test −0.28R/t, train about −0.02R/t, so most of the
  gain is in the newer slice. Cost: trades drop from ~1.2 to ~0.7 per pair
  per week. Live period since 10-19 (replay): baseline +6.4R in 14 trades,
  B4 +5.5R in 9, i.e. no difference yet.
- **Enabled 2026-11-30 at the user's request** (`htf_trend_filter: true`,
  EMA 200, slope 24 in eurusd_1h.json and gbpusd_1h.json; USDJPY stays off,
  untested). The worker already sizes its candle fetch for the gate's
  600-candle EMA warmup (lookback 650). Judge ARLB-with-B4 from
  2026-12-01 on; trades before that ran without it, so parity replays over
  windows that start earlier will show those older trades as live-only.

## Validated, live

### Order Block Retest
- **Source:** original 5-rule set (`packages/engine/src/signals/gold_strategy.py`).
- **Hypothesis:** institutional entry zones (order blocks) get retested;
  price reacts at them.
- **Result:** PF 1.16, 114 trades, +28.7% net, on the live 1H shared config
  test slice (`tuned_configs/1h.json`). Confirmed live: first real signal
  (2026-09-04) hit TP for +2.0R.
- **Verdict:** ✅ The only currently validated, live-enabled edge.
- **2026-09-25:** re-measured with live's gates. The live-equivalent test
  slice is PF 1.48 / 140 trades / 43.6% win rate, and PF 1.57 / 83 trades /
  44.6% with the new re-entry cooldown. The HTF trend gate failed (PF 1.33). See
  the 2026-09-25 entry above.
- **2026-11-06:** live stop rule set. See the 2026-11-06 entry above.

---

## Tried and ruled out — same instrument (gold), other rules

### Momentum Equilibrium, London Session Breakout, Golden Fibonacci, ATH Retest
- **Source:** original 5-rule set.
- **Result:** all score PF < 1.0 on the live 1H shared-config test slice
  (0.89 / 0.97 / 0.97 / not consistently a shared-config candidate),
  despite decent-looking isolated-tuning numbers.
- **Verdict:** ❌ Not real edge under shared-config conditions. Still
  enabled in production settings (user's deliberate choice, not a bug) but
  known to not be pulling weight.

---

## Tried and ruled out — other instruments (same strategy set)

### Order Block Retest on Silver (XAGUSD)
- **Tested:** 2026-09-08. Train PF 1.05 (296 trades) → Test PF 1.03 (124
  trades). Consistent, not overfit, but barely above breakeven.
- **Verdict:** ❌ Edge doesn't transfer to silver.

### Order Block Retest on BTC-USD
- **Tested:** 2026-09-08. Train PF 1.14 (390 trades, inflated by BTC's bull
  run) → Test PF 0.975 (132 trades), **net -4.4%**. Momentum Equilibrium
  looked strong (PF 2.0, 24 trades) but is the same rule that showed zero
  edge on gold and inconsistent results on silver — small-sample noise, not
  trusted.
- **Verdict:** ❌ Loses money out of sample.

### Order Block Retest on GBPUSD
- **Tested:** 2026-09-08. `enabled_rules: []` — not one of the 5 strategies
  passed even the training-slice bar. Order Block Retest: train PF 1.04
  (332 trades) → test PF 0.99, net -4.2%.
- **Verdict:** ❌ Cleanest "no" of the three — nothing survives.

**Conclusion from all three:** the edge is gold-specific, not a portable
"order block" property. Confirmed by the user's own domain knowledge: the
strategy was intentionally built around gold's behavior, not discovered as
a generic pattern. Cross-instrument expansion is not the lever to pull for
more signal volume — see "New strategies, gold-only" below instead.

---

## New strategies, gold-only (this round)

### Volatility Squeeze Breakout
- **Source:** new hypothesis (2026-09-08), see
  `docs/superpowers/specs/2026-09-08-volatility-squeeze-breakout-design.md`.
- **Hypothesis:** gold chops in a tight range through low-news periods,
  then expands sharply on real catalysts (Fed decisions, real-yield moves,
  USD strength shifts, geopolitical shocks) — a volatility *regime change*,
  mechanically distinct from every existing rule (all of which trade a
  *zone*, not a regime shift).
- **Tested (default tuner grid):** train slice only 4 trades over ~2 years
  of 1H gold data (need 15 minimum) — too rare to evaluate at the tuned
  baseline (squeeze_lookback=80 candles ≈ 3.3 days). The default
  coordinate-search tuner (one param at a time from baseline) never found
  a better region because it needs `squeeze_lookback` AND
  `squeeze_atr_ratio` to move together — a known limitation of one-pass
  coordinate search.
- **Exhaustive sweep (2026-09-08, 48 combos, full dataset):** found a
  promising-looking region — `squeeze_lookback=20, squeeze_atr_ratio=0.9,
  breakout_buffer_atr=0.3` → PF=2.35, 27 trades.
- **Real train/test validation of that region:** train PF 3.08-4.14 (13-27
  trades) → **test PF collapses to 0.40-1.28 (only 6-10 trades)**. The
  full-dataset "PF=2.35" was itself an artifact of searching 48
  combinations and reporting the best one (pure post-hoc selection bias) —
  exposed the moment a real held-out test set was used.
- **Verdict:** ❌ Ruled out. Fires too rarely to have real, non-overfit
  edge on gold 1H — every parameterization that fires often enough loses
  its apparent edge out of sample.

### Fibonacci Golden Zone Confluence
- **Source:** the user's own real XAU/USD trading plan (61.8% entry, ONLY
  if it aligns with an Order Block, follows a liquidity grab, and confirms
  a retest of broken structure; SL beyond 78.6%, TP at 38.2%, minimum 1:2
  R:R) — not a generic invented pattern.
- **New building block added:** `_detect_liquidity_grab` (stop-hunt
  detection: price wicks beyond a recent swing low/high then closes back
  inside) — didn't exist in the codebase before, kept as shared
  infrastructure for future strategies.
- **Diagnostic finding:** on real gold 1H data (11,442 candles), each
  individual condition is common alone (`near_618` ~55%, `order block`
  ~61%) but requiring liquidity grab AND structure retest on the *exact
  same candle* as the 61.8% touch collapsed to 17 candles (~0.15%), with
  **zero** direction-matched cases — literally 0 trades even with the R:R
  filter relaxed to 1.2.
- **Also found:** standard Fibonacci level spacing gives a raw
  38.2%→61.8% vs 61.8%→78.6% reward:risk around **1.4**, inherently below
  the plan's own stated 1:2 minimum — a real internal tension in the plan's
  literal mechanics worth knowing about independent of backtest results.
- **Relaxation tried:** liquidity grab / structure retest allowed within a
  `confluence_window` instead of requiring the exact same bar (matching how
  a discretionary trader actually reads "confluence" — things lining up
  nearby, not identically). Window=11 found 15 trades on the full dataset
  with PF=1.39 — but on a real train/test split: train PF 2.15-2.99 (4-12
  trades) → **test PF 0.56-0.81 (11-15 trades), unprofitable**. Same
  overfitting pattern as the squeeze breakout.
- **Verdict:** ❌ Ruled out. The confluence stack is either too rare
  (strict) or unprofitable once loose enough to evaluate (relaxed) — no
  parameterization tested holds up out of sample. The plan's underlying
  logic may still work for *discretionary* trading (a human reading context
  the mechanical proxies here can't capture), but it does not translate
  into a profitable systematic 1H rule as implemented.

---

### Shallow Pullback Continuation
- **Source:** the user's own trading plan hard fact #3: "In strong bullish
  moves, price may only pull back to the 23.6% level before continuing" —
  trend CONTINUATION off a shallow pullback, mechanically distinct from
  every other rule tried this session (all reversal/zone-retest concepts;
  this is the only continuation hypothesis).
- **Method:** confirmed trend (`detect_trend`) in the fib zone's direction,
  price touched 23.6% within a `pullback_window` (default 10 candles) but
  never traded through the deeper 38.2% level in that window (still
  "shallow"), then entry on a structure-break (BOS/CHoCH) confirmation
  candle.
- **Tested directly on a real train/test split** (skipped the full-dataset
  sweep step this time — the previous two strategies' sweep-then-overfit
  pattern made clear that manual sweeping before a real test-set check adds
  overfitting risk, not signal): train PF 1.456 (only 7 trades) → **test PF
  0.485 (5 trades)**. Thin sample on both sides, unprofitable out of
  sample.
- **Verdict:** ❌ Ruled out. Also confirms the shallow-pullback-236 event is
  itself fairly rare at 1H on gold, before even considering the structure
  confirmation on top of it.

---

## Trade management and news (2026-12-16)

Trigger: HFM demo 2W/10L since 2026-11-20 (-$350.60). Live stop-out review
(scratchpad analysis of the 10 SL fills): 6 of 10 were at least +0.5R first;
4 of 10 went only 1.3-1.4R against before reaching the target within 8-17 h;
4-5 were wrong calls (3-5.7R against); EURUSD+GBPUSD both stopped at the
2026-12-04 NFP release (13:30 UTC).

- **Trade protection, half off at +0.5R, rest to entry: ADOPTED, live
  2026-12-16** (spec 2026-12-16-trade-protection-design.md). EURUSD+GBPUSD
  at 0.5% risk: total +32% -> +20%, max DD 6.5% -> 2.0%, lowest vs start
  -6.5% -> -1.8%, losing weeks 49% -> 25%, win rate 45% -> 79%. Half at
  +1R was worse on every count. Gold ~0 under every rule: gold orders paused.
- **Wider stop (scripts/stop_and_news_tests.py, protection on): RULED OUT.**
  x1.25 same target: +21.4% -> +16.0%, max DD 2.4% -> 3.1%. x1.5: +5.3%,
  max DD 5.0%. The "stopped by a whisker" live trades are a minority across
  242 backtest trades; widening costs more on the rest. Gold also worse.
- **Skip entries on NFP/FOMC days: small, consistent gain.** FX all +20.9%
  vs +21.4% (same), test slice lowest vs start -1.4% -> -0.3%, max DD 1.8% ->
  1.3%, R/t +0.233 -> +0.260 (76 test trades). Gold +3.8% -> +7.8%, max DD
  7.7% -> 4.8%. Calendar is rule-based (NFP first Friday 08:30 NY, FOMC
  scheduled days); CPI not included. Not significant on its own; sensible
  for prop-firm accounts, which often restrict news trading.
- **Close open trades before NFP/FOMC: RULED OUT** (slightly worse than both).

## M15 check and pair screen on HFM data (2026-12-16, main session)

Data: HFM's own M1 history exported from MT5 (scripts/mt5/ExportHistory.mq5,
scripts/import_mt5_history.py), 2023-01 to 2026-12-16, server clock =
Europe/Athens; checked against Dukascopy UTC 1H, 0 h shift on all 6 pairs.

- **Protection on M15 exits (scripts/trade_protection_study.py), EURUSD +
  GBPUSD, 265 trades, 0.5% risk: M15 and 1H exits agree** (the 1H study
  holds). No rule: +29.5%, max DD 6.4%, lowest -4.2%, losing weeks 54%,
  longest losing run 7. Half @+0.5R: +15.7%, max DD 5.1%, lowest -2.9%,
  losing weeks 29%, run 4; test slice (70) max DD 3.1% -> 1.8%, lowest
  -1.6% -> -0.9%. Half @+0.7R: +18.5%, max DD 4.9%, losing weeks 36%, run 6,
  test max DD 3.1%. **Kept +0.5R**: steadier, which is the stated goal.
  Note: on HFM data protection cuts drawdown less than on the Yahoo
  backtest (6.4% -> 5.1% here vs 6.5% -> 2.0%).
- **ARLB on 8 more pairs (scripts/pair_screen.py, default config + EMA200
  gate, protection on, HFM 1H): all FAIL.** Test-slice R/trade: EURGBP -0.12
  (56), EURJPY -0.29 (31), GBPJPY +0.07 (38), USDCHF -0.04 (43), USDCAD +0.03
  (48), USDJPY -0.04 (28), AUDUSD +0.11 (28), NZDUSD +0.06 (30); every one
  deepens the book's max DD (1.8% -> 2.1-3.2%). The setup works on EURUSD
  (+0.33 R/t test) and weakly on GBPUSD (+0.09 R/t test, +0.05 all).

## Session-based FX test (2026-12-16, main session)

scripts/session_fx_test.py, rules committed before running (684f2dc) and
reviewed by the scalping session. HFM M1 2019-2026 from MT5. Costs: real HFM
spread + 0.4 pip + current HFM swap. ARLB idea at each pair's own session,
no per-pair tuning; 6 pairs tested, Bonferroni bar (one-sided 99.17%).

- **All 6 FAIL, negative in both periods.** R/trade A (2019-22) / B (2023-26):
  USDJPY -0.10 / -0.01, EURJPY -0.05 / -0.08, GBPJPY -0.08 / -0.12 (Tokyo,
  range 17-24 UTC, entry 00, no Mondays); AUDUSD -0.04 / -0.12, NZDUSD -0.08 /
  -0.11 (Tokyo); USDCAD -0.17 / -0.05 (New York time, range 03-08, entry 08).
  The news filter doesn't change any verdict.
- **Warning on the live setup: the London references were NEGATIVE in
  2019-2022** on HFM data with real costs: EURUSD -0.025 R/t (165 trades),
  GBPUSD -0.038 (182); positive only in 2023-2026 (EURUSD +0.13, GBPUSD +0.05).
  The ARLB edge may belong to the recent market rather than be a lasting one.
  Watch the live stop rule and the weekly parity report closely.
- **Independent check (scalping session, separate code, same files): confirmed.**
  12 of 16 figures within 0.001R, the rest within 0.011, same verdicts.
  EURUSD+GBPUSD live setup: A -0.032 R/t (95% -0.12..+0.05), B +0.087
  (+0.00..+0.17), all years +0.024 (-0.03..+0.09), n=657. **The EMA200 gate
  (B4) explains most of the A/B gap**: it was chosen on 2023-26 and works the
  wrong way on 2019-22 (the trades it removed made +0.100 R/t in A). Gate off
  is about zero in both periods. Not caused by protection or costs. 2019-26 at
  0.5% risk: +8.0%, max DD 10.6%, lowest -8.1%.
- **Status: ARLB and the B4 gate are NOT CONFIRMED on 2019-22.** Keep the
  demo at 0.25%; not for a paid challenge. Don't switch the gate off because
  of this (that would be fitting again; gate-off is ~0 in both periods).

## Gold Order Block Retest: why it loses, sweep-aware stops (2026-12-16, main session)

scripts/gold_loss_review.py. User spotted a liquidity sweep on the last gold
stop-out (stop just above the prior lower high, taken out, then price fell to
target).
- **Live paper signals Sep-Dec 2026, 35 usable trades (9 wins):** losers were
  19 wrong direction (no target within 48 h), 5 sweeps (at most 0.6R past the
  stop, then target), 2 late. Stop sitting 0-0.6 ATR beyond the nearest swing:
  8 trades, 0 wins; otherwise 9 of 27. 13 of 26 losers were +0.5R first.
  Counter-4H-trend entries won 2/11 vs 7/24.
- **Backtest on HFM 1H, protection on, spread + $0.10:** 2023-24 (primary, not
  used to form the ideas) baseline +0.027 R/t, max DD 10.2%; skip trades with
  the stop at the liquidity +0.032, DD 8.3%; move that stop to the swing +
  1 ATR +0.048, DD 8.2% (all 95% intervals span zero). 2025-26: baseline
  -0.019, skip -0.005, move -0.018. **Sweep-aware stops help a little in
  2023-24 and not at all in 2025-26; gold OBR stays about break-even, so gold
  orders stay paused.** The main loss cause is entry direction, not stops.
- **Why the 19 "wrong direction" trades lose (diagnose, 697 backtest trades):**
  consistent in 2023-24 AND 2025-26: entries where the last 5 days already
  moved our way (+0.08 / +0.05 R/t vs -0.08 / -0.15) and entries with the 4H
  EMA50 (+0.08 / +0.02 vs -0.11 / -0.12); New York-session entries negative in
  both. Live: the wrong-direction losers had a median 5-day move of +3.4 ATR
  our way vs +9.7 for winners (fading the bigger trend).
- **Filters on gold 2019-2022 (fresh HFM data, rules committed first, 2bcaf99):
  ALL FAIL.** Baseline OBR -0.062 R/t (636 trades, -19.7% at 0.5% risk, max
  DD 21.3%). F1 5-day move -0.070; F2 4H trend -0.077; F3 both -0.054 (-10.9%,
  DD 13.4%, the least bad); F4 no New York -0.097. **Gold OBR across 2019-26:
  -0.06 / +0.03 / -0.02 R/t: no edge; filters cut the damage, not the sign.
  Gold stays paused.**
- **Liquidity-sweep entry (scripts/gold_sweep_test.py, rules committed first
  37f66ab): FAIL.** 1H: a confirmed swing (3 bars each side, last 48 h,
  untaken) is swept and the candle closes back inside; enter at the close,
  stop past the sweep extreme, 2R target, protection on, 72 h expiry.
  Development 2019-22, all four variants clearly negative: no trend filter
  buffer 0.2 -0.157 R/t (1,310 trades), buffer 0.5 -0.090; with trend (4H
  EMA50 + 5-day move) buffer 0.2 -0.115, buffer 0.5 -0.083 (481 trades, best).
  Test of the best once: 2023-24 -0.071 (252), 2025-26 -0.010 (239), 2023-26
  -0.041 R/t, -10.1% at 0.5% risk, max DD 17.8%. A mechanical swing sweep is
  far too common to be an edge on gold; the user's chart read uses context
  this rule doesn't capture.
- **Which levels give real sweeps (scripts/gold_level_sweeps.py, rules
  committed first bf0fee9): NONE.** 2019-22, every first sweep of previous
  day / Asian session / previous week highs-lows, $50 round numbers and any
  1H swing, closing back inside (or with a rejection wick >= half the
  candle), scored as entry at the close, stop past the extreme + 0.2 ATR,
  2R target, 72 h, after costs. All 10 negative: best PD wick -0.024 R/t
  (196), AS wick -0.036 (308), RN wick -0.041 (336); win rates 30-36% vs
  ~33% breakeven. Wick confirmation beats close-only at every level, but
  none clears zero, so nothing was tested on 2023-26.
- **Dollar / real-yield direction filter (scripts/gold_macro_test.py, rules
  committed first 9f93230): FAIL, but the best direction lead so far.**
  20-day change of DXY and FRED DFII10 (previous day's value), buy gold only
  when falling, sell only when rising; on gold OBR, protection on, 2019-22:
  no filter -0.064 R/t (637, -20.3%, DD 21.3%); real yield -0.039 (365, DD
  10.6%); dollar -0.032 (352, DD 9.7%); both agree -0.017 (225, -1.9%, DD
  5.4%). It cuts the damage by about 90% but stays below zero, so nothing
  was tested on 2023-26. Keep it as the direction leg of any future gold
  strategy; the OBR entry itself has no edge.
- **Order block + rejection wick (scripts/gold_confluence_test.py, rules
  committed first d74a08e): not proven, but the first version above zero.**
  2019-22, protection on, after costs: order block + wick -0.036 R/t (269,
  -4.8%, DD 7.0%); order block + wick + dollar/real-yield agreement +0.011
  R/t (101 trades, +0.6%, DD 3.0%), lower bound -0.152, so it fails the bar
  and nothing was tested on 2023-26. Each confluence helped: OBR alone -0.064,
  + macro -0.017, + macro + wick +0.011. Too few trades to call it an edge.
- Live 2026-12-17: two gold paper buys, both protected (OBR-1217-01 +0.25R,
  OBR-1217-02 +1.25R), both against the 5-day move and 4H trend (that filter
  would have blocked both), stops 1.2-1.4 ATR past the nearest swing low.
- Note: this scored gold 2025-26 for OBR variants only. The scalping
  session's held-out 2025+ gold set is still unseen for any NEW gold idea.

## Session methodology note

The squeeze breakout and fib confluence attempts both went through a
"sweep many parameter combos on the full dataset, pick the best-looking
one" step before real train/test validation — and both looked strong on
the full-dataset sweep (PF 2.35, PF 1.39) then collapsed on a genuine
held-out test set. That pattern is itself informative: **a full-dataset
parameter sweep followed by cherry-picking the winner is a multiple-
comparisons trap** — searching 48+ combinations makes finding one that
looks good by chance alone the *expected* outcome, not evidence of real
edge. Shallow Pullback Continuation skipped that step (straight to a real
train/test split) and reached the same ruled-out conclusion faster and
more honestly. Future strategy attempts should default to real train/test
validation from the start, not a full-dataset sweep-then-validate.

## Open questions / not yet tried

- Other "hard facts" from the user's trading plan not yet built:
  consolidation-then-ATH-breakout-retest (partially overlaps existing
  `ath_retest`, which already scores PF < 1.0 on gold — low priority); 50%
  rule in strong momentum (already IS what `momentum_equilibrium` tests —
  already ruled out, PF 0.89 on gold).
- Web research (2026-09-08) mostly surfaced already-implemented concepts
  (liquidity sweeps, market structure) from low-credibility marketing
  content, not novel testable ideas — Point of Control / volume-profile
  "magnet" effect is one real candidate not yet tried (needs reliable
  volume data; yfinance's GC=F volume field would need verification first).
- All 3 new strategies this session were tested only on 1H. None were
  tried on 15m (the other timeframe with any existing tuning
  infrastructure) — untested, not ruled out, for that timeframe.
