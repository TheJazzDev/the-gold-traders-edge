# Gold scalping: find the reactions, then build the bot

Date: 2026-12-16. Status: approved by the user 2026-12-16.

Items marked **(my call)** were chosen by Claude, not stated by the user.

## Why

The user scalps gold by hand and wants it automated: read which way gold is
leaning, wait for a pullback to a place where price reacts, get in, take the
quick move, get out. "Quick money in, quick money out." More wins than losses.
Sometimes a trade spikes and makes $50 or more; usually it is $10-$20.

The user is certain gold has places it always reacts to, but can't list them
exactly, and wants AI to find them. So the first job is research, not a bot.

## Goals

- Find which levels and events gold reacts to on M1 and M5, how often, and at
  what times of day, compared with price touching nothing in particular.
- Turn only the proven ones into a scalping bot.
- Work on any account, from $100 up, prop firm or normal, through settings.
- Protect capital first: small losses, a daily stop, no account-ending day.

## Non-goals

- No change to the live ARLB setup, its EA, its settings or its account.
- No FX scalping yet. Gold first; FX can reuse the same tools later.
- No machine-learning model choosing trades.

## Anti-goals

- A bot that wins 80% of the time and still loses money. With a $10 win, a $50
  loss needs more than 83% wins just to break even.
- A level that looks good only because many were tried.
- Holding a loser and hoping. Every trade has a hard stop at the broker.

## Approaches considered

| | Trade-off | |
|---|---|---|
| A. Measure the reactions, then build from what works | Evidence first; no trading in the first step | **Picked by the user** |
| B. Build trend + fib pullback now, run on demo | Fastest to see; a guess that takes months to prove | |
| C. Machine-learning model decides | May find more; easiest to fool, hard to explain | |

## What we know

- Local MT5 data folder has XAUUSD history for `HFMarketsGlobal-Demo`, 2020 to
  2026-11-20, about 21 MB a year, the size expected of full M1 candles.
  `FundedNext-Server 2` has 2021-2024 plus part of 2025. Not yet exported, so
  gaps and quality are unchecked.
- Dukascopy was answering 429 on 2026-12-16. It is the backup source.
- Gold's typical M15 range at 12:00-16:00 UTC was $11.20 (Jun-Aug 2026).
- The cost we assume for gold, $0.50 a round trip, is not confirmed with HFM.
- Order Block Retest, the one live gold rule, is about zero with protection on.
  A strict fib setup failed on 1H gold. Neither was tested on M1 or M5.
- The server order path is too slow for this: 5 s polling, and 11 s from signal
  to fill on the first live order.

# Part 1: the reaction study

## Data

1. Export M1 candles, including the recorded spread, from the local MT5 files
   to CSV with a small MQL5 script.
2. **Use a separate copy of the terminal with no EA on any chart.** The desktop
   MT5 may reopen a chart with the order EA attached. It must never poll the
   live API or be able to take an order from the Railway terminal.
3. Convert broker server time to UTC, including its daylight-saving changes.
   Check by lining up known news spikes and the daily break.
4. Report candles per month, gaps, duplicates and price outliers before any
   analysis. Drop flat weekend candles.

**Split (my call):** 2020-2024 is for exploring. 2025-01-01 to 2026-11-20 is
sealed and is scored once. FundedNext 2021-2024 is a check on whether a result
depends on one broker's prices.

## Distances

Gold has gone from about $1,500 to about $4,700 in this period, so a fixed $2
means different things in different years. Distances are measured in **units**:
1 unit = the average M5 candle range (ATR) over the previous 288 M5 candles.
Reports also show dollars.

## Trend (my call)

One fixed definition. Up: the last closed M15 candle is above its 50-period EMA
and that EMA is higher than 4 candles earlier. Down: the reverse. Otherwise
there is no trend and no trade. Counter-trend touches are measured for
comparison only and can't be selected.

## The list, fixed before any result (22 candidates)

| Group | Candidates | Count |
|---|---|---|
| Pullbacks, on M1 and on M5 | fib 38.2, 50, 61.8 of the last swing; EMA 20; EMA 50; Bollinger band (20, 2) on the pullback side | 12 |
| Known prices | previous day high/low; Asian session high/low (00:00-07:00 UTC); London morning high/low (07:00-12:00); day's open; $10 steps; $50 steps | 6 |
| Stop hunts, on M1 and on M5 | break of the last swing high/low that closes back inside within 3 candles | 2 |
| Opens | first 30 minutes of London (08:00 London time) and New York (08:30 New York time), in the trend direction | 2 |

A swing point is a high or low with 5 lower highs or higher lows on each side.
It counts only once those 5 later candles have closed, so the study never uses
information a live bot would not have.

## What counts as a reaction

- **Touch:** in an uptrend, price comes down to within 0.1 unit of the level
  (mirror for a downtrend), having last closed at least 1 unit above it. Price
  poking up through a level and slipping back is not a pullback.
- **Entry:** the first M1 candle within 5 minutes of the touch that closes in
  the trend direction and on the trend side of the level. Enter at the next
  M1 open. Buys pay the spread.
- **Opens** have no level: enter on the first M1 candle in the window that
  closes in the trend direction beyond the previous candle's high or low.
- **Win:** price goes 0.6 unit our way before 0.6 unit against us, within 10
  minutes. At the summer 2026 pace that is roughly $3. Not resolved in 10
  minutes: close at market and count what it made or lost.
- If one M1 candle touches both, count a loss. Report how often that happens.

## Is it better than nothing?

- Each level is compared with **fake levels**: the same level moved by a random
  1 to 3 units, with the same trend, touch and entry rules.
- Opens are compared with random entries in the same trend direction, month
  and volatility band at other times of day.
- Intervals are computed by resampling whole days, because trades on one day
  are not independent.
- 22 tries will produce lucky winners, so results are corrected for the number
  tried (false discovery rate 10%).

A candidate goes forward if, on 2020-2024, it beats its fake levels after that
correction, makes money after mid costs, has at least 300 trades, and is
positive in at least 4 of the 5 years. **At most 3 go forward (my call).**
Time-of-day results are shown for each, but hours are not picked from them.

## Exits for the ones that go forward

Two plans are compared on 2020-2024 only, and one is kept per candidate:

| Plan | Stop | Profit |
|---|---|---|
| Quick | 0.6 unit | all out at +0.6 unit |
| Runner | 0.6 unit | half out at +0.6 unit, rest to entry, then trail 0.6 unit behind the best price |

Both close anything not yet in profit after 10 minutes. The runner is how the
user's occasional $50 spike is caught.

## Costs

| Level | Charge per round trip |
|---|---|
| Low | recorded spread |
| Mid | the larger of recorded spread and $0.30, plus $0.20 slippage |
| High | $1.00 |

MT5's recorded candle spread may understate the real one, so it is treated as a
floor and checked against live HFM quotes. Commission, if the account has one,
is added once confirmed.

**Amended 2026-12-16, before any result was seen.** Gold's unit was only
$1.14-$1.62 in 2020-2024, so a $0.50 cost was 31-45% of a unit and nothing
could pass in those years. Since 2025 Q4 the unit has been $4.30-$7.17 and the
cost 7.5-12.6%. Only range and spread were read from the sealed years to learn
this, no trade result. So:

- In 2020-2024, "makes money after mid costs" and "positive years" charge
  0.13 unit a trade, slightly above the worst of those recent quarters. Results
  at each year's own dollar cost are shown beside them.
- The bot, and the final check, trade only when the mid cost is at most 0.15
  unit. When gold is too quiet to pay the cost, it stays out.
- The final check still charges real dollar costs.

## Final check, scored once on 2025-2026

The chosen candidates trade together as one book, one position at a time, with
the daily limits below and no entries on NFP, FOMC or CPI days. Pass means all:

- average result after mid costs above zero, with the 95% interval above zero;
- not negative at high cost;
- at least 200 trades;
- at 0.25% risk per trade: largest drawdown under 4% and no day worse than
  -1.5%;
- in simulated runs, under 5% chance of breaking a 3% daily or 6% total limit.

Also reported, not pass marks: win rate, average month, losing days and weeks,
longest losing run, trades a day, and the share of trades closed in under 30
and 60 seconds. The monthly gain is reported as it is; $50-$100 a day is a hope
that depends on account size, not a test.

**If nothing passes, there is no bot.** The result goes in the strategy ledger,
and we decide together what to try next. The sealed data isn't reused to rescue
a near miss.

## What you get

A ranked table of what gold reacts to, how often against the fake levels, at
which times, and what it makes after costs; a short plain-language verdict; and
a ledger entry.

# Part 2: the bot (only if Part 1 passes)

It gets its own short design using Part 1's numbers. These points are fixed:

- **Its own EA,** deciding on the broker's own prices. No signals from our
  server, so no polling delay and no outside price feed. The server only
  receives reports.
- **Separate from ARLB:** own folder `packages/mt5-scalper` (a change under
  `packages/mt5-ea` rebuilds the live terminal), own trade marker, own on/off
  switch, and its own demo account and terminal.
- **One position sized to the risk,** not five of 0.01. Same profit and loss,
  and it looks less like the mass orders FundedNext bans.
- **Works on any account:** risk is a percentage. If 0.01 lots would risk more
  than allowed, the trade is skipped. Closing half needs 0.02 lots, so a
  smaller trade uses the Quick plan. On a normal $100 account gold will mostly
  be skipped; a cent account may solve that, and HFM's terms need checking.
- **Account settings:** risk per trade (default 0.25%), own daily stop (1.5%,
  counting open losses), total loss stop, most trades a day (10), pause after 3
  losses in a row, allowed hours, news block.
- **Never:** add to a loser, trade without a stop, or trade at the daily
  rollover.
- **Firm rules:** FundedNext allows bots on MT4/MT5 below $50K with a paid
  add-on and bans trades held for only a few seconds. Rules are rechecked, and
  confirmed with the firm, before any funded account.
- **Order of release:** MT5 Strategy Tester on real ticks, then demo, then a
  user decision. Never straight to a funded account.

## Left to the builder

File layout, export format, speed-ups, number of fake levels and resamples
(enough for stable results, fixed seed), and report layout. Analysis code lives
in `packages/engine`, split into small files, with tests for level detection,
no-lookahead, touches, exits and the time conversion.

## Needs the user's OK each time

Pushing to `main`, redeploying a terminal, changing a Railway variable, and
opening any new account.
