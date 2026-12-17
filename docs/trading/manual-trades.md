# Manual trades log

The user's own trades, logged so their decisions can later be turned into
rules and tested like the bot's ideas. Read from the HFM demo account with
`packages/engine/scripts/mt5/ExportPositions.mq5` (read-only). Times UTC.

| # | Opened | Market | Side | Lots | Entry | Stop | Target | Risk : reward | Reason (user's words) | Context at entry | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-17 20:29 | XAUUSD | Buy | 0.01 | 3,708.63 | 3,612.28 (-$96.35) | 4,200.00 (+$491.37) | 1 : 5.1 | "Pure market structure: the sell is done and a buy correction is in." Chart: up to the 4,250-4,320 zone (late-September breakdown), then a sell towards ~3,360 by mid-January. | Stop $2.69 below the 16 Dec low (3,614.97). Bot's macro filter: dollar and real yields disagree, so the bot would take neither side. Ticket 1586758618. | open |
