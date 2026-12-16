"""
Read the trade protection rule from the settings table.

Anything missing, unreadable or out of range gives the default rule (half
off at +0.5R, rest to entry), never "off": protection silently switching
off is the failure that costs money. Turning it off takes an explicit
`trade_protection_enabled = false`.
"""
import logging

from trading.protection import ProtectionRule

logger = logging.getLogger(__name__)

DEFAULT_RULE = ProtectionRule()


def _valid(rule: ProtectionRule) -> bool:
    return (0 < rule.close_fraction < 1
            and 0 < rule.trigger_r <= 3
            and -1 <= rule.stop_r < rule.trigger_r)


def read_protection_rule(session) -> ProtectionRule:
    try:
        from database.settings_repository import SettingsRepository
        repo = SettingsRepository(session)
        enabled = repo.get('trade_protection_enabled', default=True)
        rule = ProtectionRule(
            enabled=enabled is not False,
            close_fraction=float(repo.get('protection_close_fraction', default=DEFAULT_RULE.close_fraction)),
            trigger_r=float(repo.get('protection_trigger_r', default=DEFAULT_RULE.trigger_r)),
            stop_r=float(repo.get('protection_stop_r', default=DEFAULT_RULE.stop_r)),
        )
    except Exception:
        logger.error("Could not read trade protection settings, using defaults", exc_info=True)
        return DEFAULT_RULE
    if not _valid(rule):
        logger.error(f"Trade protection settings out of range ({rule}), using the default numbers")
        # an explicit "off" still wins; bad numbers never switch it back on
        return DEFAULT_RULE if rule.enabled else ProtectionRule.OFF
    return rule
