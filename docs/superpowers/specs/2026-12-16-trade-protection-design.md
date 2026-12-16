# Trade protection: half off at +0.5R, rest to breakeven

Date: 2026-12-16. Status: draft, awaiting approval.

## Why

The bot is meant to trade funded (prop firm) accounts. On a funded account the
drawdown limit is the account: one bad run ends it, however good the strategy
is over a year. The user's rule: protect capital first, bank every bit of
profit you can, and show a steady, mostly-green record that a funding firm or
investor would back. Today nothing protects a trade once it is in profit. The
EA sets the stop and target when it opens a trade and never touches them again.
On the HFM demo since 2026-11-20: 12 closed, 2 wins, -$350.60. The user saw
several of the losers in profit before they reversed.

## Evidence (backtest, 2026-12-16)

Live setup replayed (EURUSD/GBPUSD ARLB with the EMA200 trend gate, gold OBR),
mid costs, 1H candles, each trade's exit re-walked under each rule. A stop move
takes effect from the next candle, and SL wins when one candle touches both
levels. The study script will move into the repo as
`packages/engine/scripts/trade_protection_study.py` as part of this work.

- Of 289 losing trades, 55% reached +0.5R first and 21% reached +1R.
- EURUSD + GBPUSD, 211 trades, at 0.5% risk:

| Rule | Win rate | Total | Max DD | Lowest vs start | Losing weeks | Longest losing run |
|---|---|---|---|---|---|---|
| None (today) | 45% | +32% | 6.5% | -6.5% | 49% | 8 |
| Half off at +1R, rest to BE | 56% | +16% | 7.4% | -7.0% | 44% | 6 |
| Half off at +0.7R, rest to BE | 69% | +21% | 3.7% | -2.7% | 32% | 6 |
| **Half off at +0.5R, rest to BE** | **79%** | **+20%** | **2.0%** | **-1.8%** | **25%** | **3** |

  Out of sample (76 trades): 80% win rate, +0.22R/trade (95% +0.05..+0.38).
- Gold: every rule leaves it at roughly zero (best: half off at +0.5R, +6.6% over two years, 95% interval spans zero).

## Decisions (user, 2026-12-16)

1. Capital protection over total profit. Rule: **close half at +0.5R, move the
   rest's stop to entry**. The target stays where the strategy puts it (1:2).
2. **Pause gold orders.** The bot trades what makes money; gold can come back
   with a strategy that works for it.
3. The rule must be checked on 15 or 30 minute candles, not only 1H.
4. Scalping and more pairs are the next projects, once this is live and being
   monitored. Not part of this work.

## Goals

- Every EA position gets the rule the moment price reaches +0.5R, on the tick,
  whether or not our server is reachable.
- The backtest, the paper tracker (dashboard R, Telegram close messages) and
  the weekly live-vs-replay check all apply the same rule, so live and replay
  stay comparable.
- The rule's numbers (fraction, trigger R, new stop R, on/off) come from the
  server, so they can change without recompiling the EA.
- The broker result shown on the dashboard counts both halves.
- Validate the rule on 15m data before it is switched on for real orders.

## Non-goals

- Trailing stops, multiple partials, time-based exits.
- Changing entries, targets or which signals are taken.
- Scalping, a gold replacement strategy. (New pairs: screening only, see below.)

## Anti-goals (a failure even if it "works")

- A position ever left without a stop, or a stop moved backwards (towards more risk).
- Closing more than intended (e.g. the whole position) or closing twice after a restart.
- Dashboard or Telegram showing a protected trade as a loss when the account made money on it.

## Approaches considered

1. **EA manages the position (chosen).** The EA already has every open position
   and the price on each tick. It closes half and moves the stop itself. Works
   when the API is down; no added latency. The server only supplies the numbers.
2. Server sends "close half / move stop" commands on the 5 s poll. Slower, and
   protection stops when the server or the network is down, which is exactly
   when you want it. Rejected.
3. Place a second order at signal time (two half positions, one with TP at
   +0.5R). Doubles orders, the BE move still needs management code, and it
   confuses the one-signal-one-position reporting. Rejected.

## Design

### EA (`packages/mt5-ea`)
- Poll response gains one line: `PROTECT|<on 0/1>|<fraction>|<trigger_r>|<new_stop_r>`.
  Older EAs ignore unknown lines, so the server can ship first.
- At fill, remember the initial risk distance (entry-to-stop in price, the
  broker-shifted levels) per signal in terminal globals, beside `sl`/`tp`.
- New `GteProtect.mqh`, called from `OnTick` (currently empty) and from
  `OnTimer` as a fallback: for each tracked open position not yet protected,
  if favourable move >= trigger_r x risk distance:
  1. close `fraction` of the volume, rounded down to the lot step;
  2. move the stop to entry + new_stop_r x risk (never backwards, respecting
     the broker's minimum stop distance; if too close, retry next tick);
  3. record `prot` for the signal before step 1 so a restart never closes twice
     (same pattern as `try`).
- If the volume can't be split (below 2x min lot), skip the close and only move
  the stop. (Builder's call; not tested in the backtest. Irrelevant at current
  FX sizes of ~0.1-0.3 lots.)
- Report the partial: `POST /v1/ea/orders/{id}/protect` with lots closed, price,
  new stop. Repeated until answered, like fill/close.
- `PROTECT` settings are read from the latest poll; if no poll has succeeded
  since start, the EA uses the last values it saved, default on with 0.5/0.5/0.

### Server
- Settings (dashboard Controls, existing settings table + metadata):
  `trade_protection_enabled` (bool), `protection_close_fraction` (0.5),
  `protection_trigger_r` (0.5), `protection_stop_r` (0.0). Unreadable = the
  defaults above, never "off" silently.
- `ea_orders.format_poll_response` adds the `PROTECT` line.
- New route + `record_protect` storing partial lots/price/time on `BrokerFill`
  (new nullable columns, added the way `models.py` already adds columns).
- `broker_result`: R from the account's total profit on the position divided by
  the initial risk in money, not from the final exit price.
- Gold: remove `XAUUSD` from `EA_ORDER_SYMBOLS` on Railway (env var, needs the
  user's go-ahead to change prod). Gold signals keep running as paper signals
  so it can still be watched.

### Paper tracker, backtest, parity
- One shared function decides the protected outcome from candles (same rules as
  the study: trigger seen on a candle, stop move from the next candle, SL first).
- `BacktestEngine` gets an optional protection config; the outcome tracker uses
  the same function. A protected paper trade stores the blended result in
  `pnl_pips` (half at +0.5R plus half at its final exit) and a protected
  timestamp, so the dashboard R and win counts reflect it. Status stays
  CLOSED_TP/CLOSED_SL for the final leg.
- Signals opened before the switch keep their old rule.

### 15-minute validation
- Fetch 3 years of EURUSD/GBPUSD M15 history (Dukascopy's free history; builder
  may use HFM's MT5 history instead if it goes back far enough).
- Re-run the study with entries from the 1H strategy and exits walked on M15
  candles, for triggers 0.5R and 0.7R. Pass: max DD and lowest-vs-start no
  worse than the 1H result's, expectancy still positive. If 0.7R is clearly
  better on M15, set that as the default instead and tell the user.

### Pair screening (added 2026-12-16, user approved)
- From the same 15m source, fetch 3 years for EURGBP, EURJPY, GBPJPY, USDCHF,
  USDCAD, USDJPY, AUDUSD, NZDUSD (resampled to 1H for the strategy).
- Run ARLB (tuned on the train slice only, same method as EURUSD/GBPUSD) with
  the protection rule, exits on M15, mid costs per pair.
- Pass: out-of-sample positive with protection, ~50+ OOS trades, and adding it
  to the book does not raise max DD or the same-day loss (USD stacking).
  Prefer non-USD crosses when results are similar.
- Passing pairs go in as paper signals first (like USDJPY), then orders after
  the user sees the results. Failing pairs are recorded in the strategy ledger.

## Rollout

1. Server side + backtest/tracker + 15m validation.
2. EA on the HFM demo with protection on; gold orders paused.
3. Two weeks of demo fills compared with the replay, then the funded account.

## Left to the builder

File layout inside the EA, exact column names, test structure, how the 15m
data is fetched and cached.
