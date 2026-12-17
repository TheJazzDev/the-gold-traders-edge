"""
Telegram Subscriber

Sends validated signals to a Telegram bot/channel in real-time.
"""

import sys
from pathlib import Path
import logging
from datetime import datetime
from typing import Optional
import os

# Add parent directories to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# Load environment variables from .env file
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv not installed, will use system environment variables

try:
    import requests
except ImportError:
    print("❌ Error: 'requests' library not found. Install with: pip install requests")
    requests = None

from signals.subscribers.telegram_messages import (
    format_close_message,
    format_signal_message,
)

logger = logging.getLogger(__name__)


class TelegramSubscriber:
    """
    Subscriber that sends signals to Telegram.

    Features:
    - Sends formatted signal messages to Telegram chat/channel
    - Supports both bot token and chat ID configuration
    - Formats signals with emoji and clear structure
    - Handles different signal types (LONG/SHORT)
    - Non-blocking: doesn't fail if Telegram is unavailable
    """

    def __init__(
        self,
        bot_token: Optional[str] = None,
        chat_id: Optional[str] = None,
        database_url: Optional[str] = None,
    ):
        """
        Initialize Telegram subscriber.

        Args:
            bot_token: Telegram Bot API token (from @BotFather)
            chat_id: Telegram chat/channel ID to send messages to
                    (can be user ID, group ID, or @channel_username)
            database_url: If given, the `telegram_enabled` setting is
                checked before every send, so it can be flipped off from the
                admin UI without a redeploy. Without it (or on any DB error)
                sending fails open, since a DB hiccup should not silently
                blackhole trading alerts.

        Environment Variables (if args not provided):
            TELEGRAM_BOT_TOKEN: Bot token
            TELEGRAM_CHAT_ID: Chat ID
        """
        # Get credentials from args or environment
        self.bot_token = bot_token or os.getenv("TELEGRAM_BOT_TOKEN")
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        self.database_url = database_url

        # Validate configuration
        if not self.bot_token or not self.chat_id:
            logger.warning(
                "⚠️  Telegram credentials not configured. "
                "Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID environment variables."
            )
            self.enabled = False
        else:
            self.enabled = True
            logger.info(f"✅ TelegramSubscriber initialized: Chat ID {self.chat_id}")

        # Telegram API base URL
        self.api_url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"

    def _enabled_in_settings(self, key: str = 'telegram_enabled', default: bool = True) -> bool:
        """Check a boolean notification setting. Fails open on any error —
        a DB hiccup should not silently blackhole trading alerts."""
        if not self.database_url:
            return True
        try:
            from database.connection import DatabaseManager
            from database.models import Base
            from database.settings_repository import SettingsRepository

            db_manager = DatabaseManager(self.database_url)
            with db_manager.session_scope() as session:
                Base.metadata.create_all(bind=session.get_bind())
                repo = SettingsRepository(session)
                repo.initialize_defaults()
                return bool(repo.get(key, default=default))
        except Exception as e:
            logger.debug(f"Could not check {key} setting, defaulting to {default}: {e}")
            return default

    def __call__(self, signal):
        """
        Receive and send signal to Telegram.

        This method is called by the signal generator when a new signal is published.

        Args:
            signal: ValidatedSignal instance
        """
        if not self.enabled:
            logger.debug("Telegram subscriber disabled - skipping")
            return

        try:
            self.send_signal(signal)
        except Exception as e:
            # Non-blocking: log error but don't crash
            logger.error(f"Failed to send signal to Telegram: {e}", exc_info=True)

    def send_signal(self, validated_signal) -> bool:
        """
        Send validated signal to Telegram.

        Args:
            validated_signal: ValidatedSignal from signal generator

        Returns:
            True if sent successfully, False otherwise
        """
        if not self.enabled:
            return False

        if not self._enabled_in_settings():
            logger.info("Telegram disabled via settings - skipping signal")
            return False

        if requests is None:
            logger.error("Cannot send Telegram message: 'requests' library not installed")
            return False

        message = self._format_signal_message(validated_signal)
        message_id = self._post(message)
        if message_id is None:
            return False
        logger.info(f"📱 Signal sent to Telegram: {getattr(validated_signal, 'reference_id', None)}")
        self._remember_message(getattr(validated_signal, 'reference_id', None), message_id)
        return True

    def _post(self, text: str, reply_to: Optional[int] = None) -> Optional[int]:
        """Send one message; its Telegram message_id, or None if it failed.
        With `reply_to`, Telegram shows it as a reply quoting that message
        (and still sends it if that message was deleted)."""
        payload = {"chat_id": self.chat_id, "text": text, "parse_mode": "HTML"}
        if reply_to:
            payload["reply_parameters"] = {"message_id": int(reply_to), "allow_sending_without_reply": True}
        try:
            response = requests.post(self.api_url, json=payload, timeout=10)
        except requests.exceptions.RequestException as e:
            logger.error(f"Failed to send Telegram message: {e}")
            return None
        if response.status_code != 200:
            logger.error(f"Telegram API error: {response.status_code} - {response.text}")
            return None
        try:
            return int(response.json()["result"]["message_id"])
        except Exception:
            return 0  # sent, but no id to reply to later

    def _remember_message(self, reference_id: Optional[str], message_id: int) -> None:
        """Save the signal's message id so follow-ups can reply to it."""
        if not (self.database_url and reference_id and message_id):
            return
        try:
            from database.connection import DatabaseManager
            from database.models import Signal
            with DatabaseManager(self.database_url).session_scope() as session:
                row = session.query(Signal).filter(Signal.reference_id == reference_id).first()
                if row is not None:
                    row.telegram_message_id = message_id
        except Exception as e:
            logger.error(f"Could not save the Telegram message id for {reference_id}: {e}")

    def send_close_notification(
        self,
        *,
        reference_id: Optional[str],
        symbol: str,
        direction: str,
        strategy_name: str,
        entry_price: float,
        exit_price: Optional[float],
        outcome: str,
        r_multiple: Optional[float],
        stop_loss: Optional[float] = None,
        protected: bool = False,
        reply_to: Optional[int] = None,
    ) -> bool:
        """
        Notify Telegram that a signal resolved (TP hit, SL hit, or expired
        with no resolution). Previously nothing sent a message when a
        signal closed — only creation did — so a signal could sit "live"
        in the UI for hours with no way to tell from Telegram whether it
        had actually resolved.

        Args:
            outcome: "closed_tp", "closed_sl", or "expired"
            r_multiple: pnl_pips / risk_pips, or None for an expiry

        Returns:
            True if sent successfully, False otherwise (including when
            disabled by settings)
        """
        if not self.enabled:
            return False

        if not self._enabled_in_settings('telegram_enabled'):
            logger.info("Telegram disabled via settings - skipping close notification")
            return False

        if not self._enabled_in_settings('notify_on_trade_close', default=True):
            logger.debug("notify_on_trade_close disabled - skipping close notification")
            return False

        message = format_close_message(
            reference_id=reference_id,
            symbol=symbol,
            direction=direction,
            strategy_name=strategy_name,
            entry_price=entry_price,
            exit_price=exit_price,
            outcome=outcome,
            r_multiple=r_multiple,
            stop_loss=stop_loss,
            protected=protected,
        )

        return self._send_follow_up(message, reply_to)

    def send_protect_notification(self, *, reference_id: Optional[str], symbol: str, entry_price: float,
                                  trigger_price: float, banked_r: float, close_fraction: float = 0.5,
                                  trigger_r: float = 0.5, reply_to: Optional[int] = None) -> bool:
        """Trade protection closed part and moved the stop (a reply to the signal)."""
        from signals.subscribers.telegram_messages import format_protect_message
        message = format_protect_message(reference_id=reference_id, symbol=symbol, entry_price=entry_price,
                                         trigger_price=trigger_price, banked_r=banked_r,
                                         close_fraction=close_fraction, trigger_r=trigger_r)
        return self._send_follow_up(message, reply_to)

    def _send_follow_up(self, message: str, reply_to: Optional[int]) -> bool:
        if not self.enabled or not self._enabled_in_settings() or requests is None:
            return False
        return self._post(message, reply_to=reply_to) is not None

    def _format_signal_message(self, signal) -> str:
        return format_signal_message(signal)

    def send_custom_message(self, message: str) -> bool:
        """
        Send a custom message to Telegram.

        Args:
            message: Message text to send

        Returns:
            True if sent successfully, False otherwise
        """
        if not self.enabled:
            return False

        if not self._enabled_in_settings():
            logger.info("Telegram disabled via settings - skipping message")
            return False

        if requests is None:
            logger.error("Cannot send Telegram message: 'requests' library not installed")
            return False

        return self._post(message) is not None

    def send_test_message(self) -> bool:
        """
        Send a test message to verify bot configuration.

        Returns:
            True if test successful, False otherwise
        """
        test_message = """
🤖 <b>Gold Trader's Edge - Signal Bot</b>

✅ Bot is connected and ready!

You will receive real-time trading signals here.
"""
        return self.send_custom_message(test_message.strip())


if __name__ == "__main__":
    """Test Telegram subscriber."""
    from signals.realtime_generator import ValidatedSignal
    import pandas as pd

    print("=" * 70)
    print("🧪 TESTING TELEGRAM SUBSCRIBER")
    print("=" * 70)

    # Create subscriber
    print("\n1. Creating Telegram subscriber...")
    subscriber = TelegramSubscriber()

    if not subscriber.enabled:
        print("\n⚠️  Telegram not configured!")
        print("Set these environment variables:")
        print("  export TELEGRAM_BOT_TOKEN='your_bot_token'")
        print("  export TELEGRAM_CHAT_ID='your_chat_id'")
        print("\nTo create a bot:")
        print("  1. Message @BotFather on Telegram")
        print("  2. Send /newbot and follow instructions")
        print("  3. Copy the bot token")
        print("  4. Get your chat ID from @userinfobot")
        exit(1)

    # Send test message
    print("\n2. Sending test message...")
    if subscriber.send_test_message():
        print("   ✅ Test message sent!")
    else:
        print("   ❌ Failed to send test message")
        exit(1)

    # Create a test signal
    print("\n3. Creating test LONG signal...")
    test_signal = ValidatedSignal(
        timestamp=pd.Timestamp.now(),
        symbol="XAUUSD",
        timeframe="4H",
        strategy_name="Momentum Equilibrium",
        direction="LONG",
        entry_price=2650.50,
        stop_loss=2635.20,
        take_profit=2681.10,
        confidence=0.75,
        risk_pips=153.0,
        reward_pips=306.0,
        risk_reward_ratio=2.0,
        notes="Test signal from Telegram subscriber",
        current_price=2650.50
    )

    # Send signal
    print("\n4. Sending LONG signal to Telegram...")
    if subscriber.send_signal(test_signal):
        print("   ✅ LONG signal sent!")
    else:
        print("   ❌ Failed to send LONG signal")

    # Create SHORT signal
    print("\n5. Creating test SHORT signal...")
    test_signal_short = ValidatedSignal(
        timestamp=pd.Timestamp.now(),
        symbol="XAUUSD",
        timeframe="4H",
        strategy_name="Momentum Equilibrium",
        direction="SHORT",
        entry_price=2650.50,
        stop_loss=2665.80,
        take_profit=2619.90,
        confidence=0.82,
        risk_pips=153.0,
        reward_pips=306.0,
        risk_reward_ratio=2.0,
        notes="Bearish momentum detected",
        current_price=2650.50
    )

    # Send SHORT signal
    print("\n6. Sending SHORT signal to Telegram...")
    if subscriber.send_signal(test_signal_short):
        print("   ✅ SHORT signal sent!")
    else:
        print("   ❌ Failed to send SHORT signal")

    print("\n" + "=" * 70)
    print("✅ TELEGRAM SUBSCRIBER TEST COMPLETE!")
    print("=" * 70)
    print("\n📱 Check your Telegram chat for the messages!")
