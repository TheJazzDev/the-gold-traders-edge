"""
Settings Models for Database-Driven Configuration

Allows runtime configuration changes without redeploying the service.
Settings are stored in PostgreSQL and can be updated via web admin panel.
"""

from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, JSON, Enum as SQLEnum
from sqlalchemy.sql import func
from database.models import Base
import enum


class SettingCategory(enum.Enum):
    """Categories for organizing settings"""
    TRADING = "trading"
    RISK_MANAGEMENT = "risk_management"
    STRATEGIES = "strategies"
    NOTIFICATIONS = "notifications"
    SYSTEM = "system"


class Setting(Base):
    """
    System-wide configuration settings.

    This table stores all configurable parameters that can be modified
    through the admin panel without redeploying the service.
    """
    __tablename__ = 'settings'

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Setting identification
    key = Column(String(100), unique=True, nullable=False, index=True)
    category = Column(SQLEnum(SettingCategory), nullable=False, index=True)

    # Value (stored as string, converted to appropriate type by application)
    value = Column(String(500), nullable=False)
    value_type = Column(String(20), nullable=False)  # 'string', 'int', 'float', 'bool', 'json'
    default_value = Column(String(500), nullable=False)

    # Metadata
    description = Column(String(500))
    unit = Column(String(20))  # '%', 'USD', 'pips', etc.
    min_value = Column(Float)
    max_value = Column(Float)

    # UI hints
    editable = Column(Boolean, default=True)  # Can be changed via UI
    requires_restart = Column(Boolean, default=False)  # Does changing this require service restart?

    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    last_modified_by = Column(String(100))  # User who last changed this setting

    def get_typed_value(self):
        """Convert string value to appropriate Python type"""
        if self.value_type == 'bool':
            return self.value.lower() in ['true', '1', 'yes']
        elif self.value_type == 'int':
            return int(self.value)
        elif self.value_type == 'float':
            return float(self.value)
        elif self.value_type == 'json':
            import json
            return json.loads(self.value)
        else:
            return self.value

    def set_typed_value(self, value):
        """Set value from Python type"""
        if self.value_type == 'bool':
            self.value = 'true' if value else 'false'
        elif self.value_type == 'json':
            import json
            self.value = json.dumps(value)
        else:
            self.value = str(value)

    def __repr__(self):
        return f"<Setting(key='{self.key}', value='{self.value}', category='{self.category.value}')>"


# Default settings that will be seeded on first run
DEFAULT_SETTINGS = [
    # ==================== TRADING SETTINGS ====================
    {
        'key': 'auto_trading_enabled',
        'category': SettingCategory.TRADING,
        'value': 'false',
        'value_type': 'bool',
        'default_value': 'false',
        'description': 'Enable automatic trade execution on MT5 account',
        'editable': True,
        'requires_restart': True,
    },
    {
        'key': 'trading_symbol',
        'category': SettingCategory.TRADING,
        'value': 'XAUUSD',
        'value_type': 'string',
        'default_value': 'XAUUSD',
        'description': 'Trading symbol (default: Gold)',
        'editable': True,
        'requires_restart': True,
    },
    {
        'key': 'dry_run_mode',
        'category': SettingCategory.TRADING,
        'value': 'false',
        'value_type': 'bool',
        'default_value': 'false',
        'description': 'Dry run mode - log trades but don\'t execute them',
        'editable': True,
        'requires_restart': True,
    },
    {
        'key': 'enabled_timeframes',
        'category': SettingCategory.TRADING,
        # Only 1h is validated/tuned and actually started by the worker
        # (see TIMEFRAMES in run_multi_timeframe_service.py). This setting
        # is informational only — changing it does not start/stop workers.
        'value': '["1h"]',
        'value_type': 'json',
        'default_value': '["1h"]',
        'description': 'Timeframes actually monitored for signals (read-only reflection of TIMEFRAMES in the worker)',
        'editable': False,
        'requires_restart': True,
    },

    # Trade protection (trading/protection.py): once a trade reaches
    # +trigger R, close `fraction` of it and move the rest's stop to
    # stop R. Read on every EA poll and every paper-tracker candle.
    {
        'key': 'trade_protection_enabled',
        'category': SettingCategory.TRADING,
        'value': 'true',
        'value_type': 'bool',
        'default_value': 'true',
        'description': 'Protect trades in profit: close part at the trigger and move the stop on the rest',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'protection_close_fraction',
        'category': SettingCategory.TRADING,
        'value': '0.5',
        'value_type': 'float',
        'default_value': '0.5',
        'description': 'Share of the position closed when the trigger is reached (0.5 = half)',
        'min_value': 0.1,
        'max_value': 0.9,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'protection_trigger_r',
        'category': SettingCategory.TRADING,
        'value': '0.5',
        'value_type': 'float',
        'default_value': '0.5',
        'description': 'Profit, in R (multiples of the risk), at which part is closed and the stop moves',
        'unit': 'R',
        'min_value': 0.1,
        'max_value': 3.0,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'protection_stop_r',
        'category': SettingCategory.TRADING,
        'value': '0.0',
        'value_type': 'float',
        'default_value': '0.0',
        'description': 'Where the stop on the rest moves, in R from entry (0 = breakeven)',
        'unit': 'R',
        'min_value': -1.0,
        'max_value': 2.0,
        'editable': True,
        'requires_restart': False,
    },

    {
        'key': 'skip_news_days',
        'category': SettingCategory.TRADING,
        'value': 'true',
        'value_type': 'bool',
        'default_value': 'true',
        'description': 'No new trades on US jobs report (NFP) and Fed decision (FOMC) days',
        'editable': True,
        'requires_restart': False,
    },

    # ==================== RISK MANAGEMENT ====================
    {
        'key': 'max_risk_per_trade',
        'category': SettingCategory.RISK_MANAGEMENT,
        'value': '1.0',
        'value_type': 'float',
        'default_value': '1.0',
        'description': 'Maximum risk per trade',
        'unit': '%',
        'min_value': 0.1,
        'max_value': 10.0,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'max_positions',
        'category': SettingCategory.RISK_MANAGEMENT,
        'value': '5',
        'value_type': 'int',
        'default_value': '5',
        'description': 'Maximum number of concurrent positions',
        'min_value': 1,
        'max_value': 20,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'max_daily_loss',
        'category': SettingCategory.RISK_MANAGEMENT,
        'value': '3.0',
        'value_type': 'float',
        'default_value': '3.0',
        'description': 'Maximum daily loss limit',
        'unit': '%',
        'min_value': 1.0,
        'max_value': 20.0,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'max_weekly_loss',
        'category': SettingCategory.RISK_MANAGEMENT,
        'value': '10.0',
        'value_type': 'float',
        'default_value': '10.0',
        'description': 'Maximum weekly loss limit',
        'unit': '%',
        'min_value': 3.0,
        'max_value': 50.0,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'max_correlated_positions',
        'category': SettingCategory.RISK_MANAGEMENT,
        'value': '2',
        'value_type': 'int',
        'default_value': '2',
        'description': 'Maximum positions in correlated pairs',
        'min_value': 1,
        'max_value': 10,
        'editable': True,
        'requires_restart': False,
    },

    # ==================== STRATEGY SETTINGS ====================
    {
        'key': 'enabled_strategies',
        'category': SettingCategory.STRATEGIES,
        # Only order_block_retest survived shared-config, out-of-sample
        # validation — every other rule tried (5 legacy + 3 new hypotheses)
        # was ruled out and its code deleted; see
        # docs/superpowers/specs/strategy-ledger.md. Listing a ruled-out
        # name here is harmless (GoldStrategy.rules_enabled simply has no
        # such key to toggle), but there's nothing left to enable.
        'value': '["order_block_retest"]',
        'value_type': 'json',
        'default_value': '["order_block_retest"]',
        'description': 'List of enabled trading strategies (applied live, on the next candle close — no restart needed)',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'enabled_forex_symbols',
        'category': SettingCategory.STRATEGIES,
        # GBPUSD/EURUSD's ForexSessionStrategy worker runs live (real data
        # feed, heartbeat, restart-protection) from the moment it's
        # deployed, but its single rule (asian_range_london_breakout) only
        # fires for a symbol listed here. Empty by default — both symbols
        # ship disabled until explicitly approved to go live. See
        # docs/superpowers/specs/2026-09-09-gbpusd-eurusd-worker-wiring-design.md.
        # Deliberately a separate setting from enabled_strategies, which
        # keeps its exact current shape/meaning (a flat list of gold rule
        # names) since apps/web's live admin toggle depends on that shape.
        'value': '[]',
        'value_type': 'json',
        'default_value': '[]',
        'description': 'Forex symbols (GBPUSD/EURUSD/USDJPY) whose ForexSessionStrategy rule is live (applied on the next candle close — no restart needed)',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'min_rr_ratio',
        'category': SettingCategory.STRATEGIES,
        'value': '1.5',
        'value_type': 'float',
        'default_value': '1.5',
        'description': 'Minimum risk:reward ratio for signals',
        'min_value': 1.0,
        'max_value': 5.0,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'min_confidence',
        'category': SettingCategory.STRATEGIES,
        'value': '0.6',
        'value_type': 'float',
        'default_value': '0.6',
        'description': 'Minimum confidence score for signals',
        'unit': '',
        'min_value': 0.0,
        'max_value': 1.0,
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'duplicate_window_hours',
        'category': SettingCategory.STRATEGIES,
        'value': '4',
        'value_type': 'int',
        'default_value': '4',
        'description': 'Hours to check for duplicate signals',
        'unit': 'hours',
        'min_value': 1,
        'max_value': 24,
        'editable': True,
        'requires_restart': False,
    },

    # ==================== NOTIFICATION SETTINGS ====================
    {
        'key': 'telegram_enabled',
        'category': SettingCategory.NOTIFICATIONS,
        # Telegram has been the only channel actually notifying the user of
        # live signals; default to on so this setting (now actually
        # enforced — see TelegramSubscriber._enabled_in_settings) doesn't
        # silently go dark on a fresh DB.
        'value': 'true',
        'value_type': 'bool',
        'default_value': 'true',
        'description': 'Enable Telegram notifications for signals (now actually enforced, not just a label)',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'email_enabled',
        'category': SettingCategory.NOTIFICATIONS,
        'value': 'false',
        'value_type': 'bool',
        'default_value': 'false',
        'description': 'Enable email notifications for signals',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'notify_on_signal',
        'category': SettingCategory.NOTIFICATIONS,
        'value': 'true',
        'value_type': 'bool',
        'default_value': 'true',
        'description': 'Send notification when signal is generated',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'notify_on_trade_open',
        'category': SettingCategory.NOTIFICATIONS,
        'value': 'true',
        'value_type': 'bool',
        'default_value': 'true',
        'description': 'Send notification when trade is opened',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'notify_on_trade_close',
        'category': SettingCategory.NOTIFICATIONS,
        'value': 'true',
        'value_type': 'bool',
        'default_value': 'true',
        'description': 'Send notification when trade is closed',
        'editable': True,
        'requires_restart': False,
    },

    # ==================== SYSTEM SETTINGS ====================
    {
        'key': 'service_status',
        'category': SettingCategory.SYSTEM,
        'value': 'running',
        'value_type': 'string',
        'default_value': 'running',
        'description': 'Deprecated: never read anywhere. Real worker status is now derived live from worker_heartbeat by /v1/signals/service/status and /v1/settings/service/status.',
        'editable': False,
        'requires_restart': False,
    },
    {
        'key': 'worker_heartbeat',
        'category': SettingCategory.SYSTEM,
        'value': '{}',
        'value_type': 'json',
        'default_value': '{}',
        'description': (
            "Internal: JSON heartbeat written by the worker roughly every "
            "15s (updated_at, start_time, per-timeframe is_running/"
            "candles_processed/signals_generated). Read by the service "
            "status API endpoints instead of guessing liveness from signal "
            "staleness."
        ),
        'editable': False,
        'requires_restart': False,
    },
    {
        'key': 'worker_latest_candles',
        'category': SettingCategory.SYSTEM,
        'value': '{}',
        'value_type': 'json',
        'default_value': '{}',
        'description': (
            "Internal: newest candle time (naive UTC) each worker's data feed "
            "returned, written with the heartbeat. The API's candle watchdog "
            "alerts on Telegram when one stops moving."
        ),
        'editable': False,
        'requires_restart': False,
    },
    {
        'key': 'log_level',
        'category': SettingCategory.SYSTEM,
        'value': 'INFO',
        'value_type': 'string',
        'default_value': 'INFO',
        'description': 'Logging level (DEBUG/INFO/WARNING/ERROR)',
        'editable': True,
        'requires_restart': False,
    },
    {
        'key': 'data_feed_type',
        'category': SettingCategory.SYSTEM,
        'value': 'yahoo',
        'value_type': 'string',
        'default_value': 'yahoo',
        'description': 'Data feed provider (yahoo/mt5/metaapi)',
        'editable': True,
        'requires_restart': True,
    },
    {
        'key': 'weekly_report_last_sent_at',
        'category': SettingCategory.SYSTEM,
        'value': '',
        'value_type': 'string',
        'default_value': '',
        'description': 'Internal: ISO timestamp of when the weekly Telegram performance report was last sent. Persisted so the schedule survives service restarts.',
        'editable': False,
        'requires_restart': False,
    },
    {
        'key': 'last_processed_candle_by_timeframe',
        'category': SettingCategory.SYSTEM,
        'value': '{}',
        'value_type': 'json',
        'default_value': '{}',
        'description': (
            "Deprecated: superseded by last_processed_candle_by_worker "
            "(keyed by \"SYMBOL:timeframe\" instead of bare timeframe, "
            "since two workers can share a timeframe string once more than "
            "one symbol runs live). Left in place, unread by any worker, "
            "only as the source for a one-time seed migration — see "
            "docs/superpowers/specs/2026-09-09-gbpusd-eurusd-worker-wiring-design.md."
        ),
        'editable': False,
        'requires_restart': False,
    },
    {
        'key': 'last_processed_candle_by_worker',
        'category': SettingCategory.SYSTEM,
        'value': '{}',
        'value_type': 'json',
        'default_value': '{}',
        'description': (
            "Internal: JSON map of \"SYMBOL:timeframe\" -> ISO timestamp of "
            "the last candle actually evaluated for signals. Persisted so a "
            "worker restarted mid-candle (e.g. by a deploy) never "
            "re-evaluates and re-signals on a candle it already processed "
            "— see the 2026-09-08 duplicate-signal incident in "
            "docs/superpowers/specs/strategy-ledger.md. Keyed by worker_id "
            "rather than bare timeframe so two workers on the same "
            "timeframe (e.g. XAUUSD:1h and GBPUSD:1h) don't collide."
        ),
        'editable': False,
        'requires_restart': False,
    },
]
