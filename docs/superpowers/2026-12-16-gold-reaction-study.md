# What does gold react to on M1 and M5?

2026-12-16. Design: `specs/2026-12-16-gold-scalping-design.md`. Script:
`packages/engine/scripts/scalp_reactions.py`.

**Answer: none of the 22 levels and events reacts strongly enough to pay for
the trade.** The rule set beforehand sends nothing forward, so no bot was built
and 2025-2026 trade results were never looked at.

- Data: HFM gold M1, 2020-2024, 161,996 entries. Second broker: FundedNext 2021-2024.
- 1 unit = gold's average M5 range (about $4.30 in 2026 Q4). Win and stop are 0.6 unit, within 10 minutes.
- Cost charged: 0.13 unit, about $0.54 at today's pace.

| Level or event | Trades | Average before costs | Fakes | Better by (95%) | After cost | FundedNext: better by |
|---|---|---|---|---|---|---|
| new york open | 1,233 | +0.015 | -0.009 | +0.024 (-0.012 to +0.059) | -0.115 | +0.019 |
| stop hunt M1 | 9,744 | +0.008 | -0.006 | +0.014 (-0.000 to +0.029) | -0.122 | +0.005 |
| Bollinger M1 | 29,692 | -0.001 | -0.014 | +0.014 (-0.000 to +0.028) | -0.131 | +0.022 |
| $10 steps | 6,564 | +0.004 | -0.006 | +0.010 (-0.005 to +0.025) | -0.126 | +0.009 |
| fib 38.2 M5 | 7,226 | +0.004 | -0.005 | +0.009 (-0.006 to +0.024) | -0.126 | -0.001 |
| Asian high/low | 3,542 | +0.002 | -0.007 | +0.009 (-0.012 to +0.030) | -0.128 | +0.016 |
| fib 61.8 M1 | 9,237 | -0.001 | -0.010 | +0.009 (-0.005 to +0.022) | -0.131 | +0.009 |
| previous day high/low | 2,315 | -0.000 | -0.008 | +0.008 (-0.017 to +0.033) | -0.130 | +0.010 |
| fib 50.0 M1 | 7,312 | -0.001 | -0.009 | +0.008 (-0.008 to +0.023) | -0.131 | -0.007 |
| EMA50 M5 | 10,154 | +0.000 | -0.005 | +0.005 (-0.008 to +0.018) | -0.130 | -0.000 |
| London high/low | 2,459 | -0.002 | -0.007 | +0.005 (-0.020 to +0.030) | -0.132 | -0.005 |
| day open | 3,459 | +0.007 | +0.004 | +0.003 (-0.017 to +0.023) | -0.123 | -0.006 |
| Bollinger M5 | 10,294 | +0.003 | +0.000 | +0.003 (-0.011 to +0.017) | -0.127 | +0.016 |
| fib 50.0 M5 | 7,588 | +0.002 | +0.000 | +0.002 (-0.013 to +0.016) | -0.128 | +0.006 |
| EMA20 M1 | 6,467 | -0.007 | -0.007 | +0.001 (-0.016 to +0.017) | -0.137 | -0.006 |
| EMA20 M5 | 11,916 | -0.000 | -0.000 | +0.000 (-0.012 to +0.012) | -0.130 | -0.001 |
| fib 38.2 M1 | 5,406 | -0.007 | -0.003 | -0.003 (-0.021 to +0.014) | -0.137 | -0.006 |
| EMA50 M1 | 10,999 | -0.010 | -0.005 | -0.005 (-0.018 to +0.008) | -0.140 | -0.002 |
| $50 steps | 1,192 | -0.014 | -0.007 | -0.006 (-0.043 to +0.031) | -0.144 | -0.021 |
| fib 61.8 M5 | 7,345 | -0.009 | -0.002 | -0.008 (-0.022 to +0.007) | -0.139 | -0.017 |
| london open | 1,242 | -0.017 | -0.008 | -0.008 (-0.041 to +0.025) | -0.147 | -0.009 |
| stop hunt M5 | 6,610 | -0.019 | -0.007 | -0.012 (-0.027 to +0.003) | -0.149 | -0.007 |

- The best one earns 0.015 unit before costs, against a cost of 0.13.
- Even the top of the 95% range for the best candidate is below zero after
  costs (-0.082 on HFM, -0.084 on FundedNext), and no
  candidate had a single positive year.
- The M1 Bollinger band is the only one to beat its fakes after correcting for
  22 tries, and only on FundedNext: a real but tiny reaction, about a sixth of
  the cost.
- Checks: pure noise gives false alarms at the expected rate; a planted bounce
  is found; a separate plain rewrite reproduced 271 of 271 entries and results.
- Holding 30 minutes to 4 hours was looked at afterwards as a hint only. Most
  results are no different from zero; M1 fib 38.2 and M1 stop hunts lean
  positive at 4 hours, which is expected by luck across 88 looks.

Limits: fixed definitions, one trend rule, candles rather than ticks. It does
not test a person's judgement, only these rules.
