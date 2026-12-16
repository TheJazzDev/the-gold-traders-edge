"""
High-impact US release days: no new trades on these (strategy ledger,
2026-12-16). On NFP and Fed decision days price can jump 30-100 pips in
seconds and reverse, stopping trades that were not wrong; two live
stop-outs on 2026-12-04 came at the 13:30 UTC jobs report.

The calendar is rule-based, not fetched:
- NFP: first Friday of the month, 08:30 New York time. The BLS sometimes
  moves it (e.g. the 2025 shutdown); those weeks are missed or misplaced.
- FOMC: scheduled decision days (second day of each meeting), 14:00 New
  York time. Add each year's dates when the Fed publishes them; until then
  only NFP is filtered for that year (a warning is logged).
CPI is not included.
"""
import logging
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas as pd

logger = logging.getLogger(__name__)

NEW_YORK = ZoneInfo('America/New_York')
UTC = ZoneInfo('UTC')

FOMC_DECISION_DAYS = [
    '2023-02-01', '2023-03-22', '2023-05-03', '2023-06-14', '2023-07-26', '2023-09-20', '2023-11-01', '2023-12-13',
    '2024-01-31', '2024-03-20', '2024-05-01', '2024-06-12', '2024-07-31', '2024-09-18', '2024-11-07', '2024-12-18',
    '2025-01-29', '2025-03-19', '2025-05-07', '2025-06-18', '2025-07-30', '2025-09-17', '2025-10-29', '2025-12-10',
    '2026-01-28', '2026-03-18', '2026-04-29', '2026-06-17', '2026-07-29', '2026-09-16', '2026-10-28', '2026-12-09',
]
FOMC_KNOWN_THROUGH = 2026
FIRST_YEAR, LAST_YEAR = 2023, 2035


def _utc(day: date, hour: int, minute: int) -> pd.Timestamp:
    local = datetime.combine(day, time(hour, minute), tzinfo=NEW_YORK)
    return pd.Timestamp(local.astimezone(UTC).replace(tzinfo=None))


@lru_cache(maxsize=1)
def news_releases() -> tuple:
    """UTC (naive) times of NFP and FOMC releases, sorted."""
    out = []
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        for month in range(1, 13):
            first = date(year, month, 1)
            out.append(_utc(first + timedelta(days=(4 - first.weekday()) % 7), 8, 30))
    out += [_utc(date.fromisoformat(d), 14, 0) for d in FOMC_DECISION_DAYS]
    return tuple(sorted(out))


@lru_cache(maxsize=1)
def _news_days() -> frozenset:
    return frozenset(r.date() for r in news_releases())


_warned_years = set()


def is_news_day(when) -> bool:
    """True when `when` (UTC, naive or tz-aware) falls on a release day (UTC date)."""
    ts = pd.Timestamp(when)
    if ts.tzinfo is not None:
        ts = ts.tz_convert('UTC').tz_localize(None)
    if ts.year > FOMC_KNOWN_THROUGH and ts.year not in _warned_years:
        _warned_years.add(ts.year)
        logger.warning(f"news_calendar: no FOMC dates for {ts.year}; only NFP is filtered. "
                       f"Add them to FOMC_DECISION_DAYS.")
    return ts.date() in _news_days()
