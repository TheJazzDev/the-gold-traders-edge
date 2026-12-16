"""
Broker server time to UTC.

Both brokers are at UTC+2 in winter and UTC+3 in summer, but change on
different dates. FundedNext follows New York (its history has no candles at
all in the hour after server midnight, gold's daily break). HFM follows
Europe: it does have candles in that hour, only in the weeks when the US has
changed its clocks and Europe has not.
"""
import pandas as pd

NEW_YORK = 'America/New_York'
# source -> (zone whose clock changes it follows, hours the server is ahead of that zone)
SERVERS = {'fundednext': (NEW_YORK, 7), 'hfm': ('Europe/Athens', 0)}


def server_to_utc(index: pd.DatetimeIndex, source: str) -> pd.DatetimeIndex:
    zone, ahead = SERVERS[source]
    # The changes happen on Sunday mornings, when gold is closed.
    return ((index - pd.Timedelta(hours=ahead))
            .tz_localize(zone, ambiguous=False, nonexistent='shift_forward')
            .tz_convert('UTC').tz_localize(None))


def utc_to_zone(index: pd.DatetimeIndex, zone: str) -> pd.DatetimeIndex:
    """Naive local wall-clock time in `zone`."""
    return index.tz_localize('UTC').tz_convert(zone).tz_localize(None)
