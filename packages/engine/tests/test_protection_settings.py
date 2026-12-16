"""The protection rule comes from settings; anything unreadable falls back to the defaults."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / 'src'))

from database.connection import DatabaseManager
from database.models import Base
from database.settings_models import Setting
from database.settings_repository import SettingsRepository
from trading.protection import ProtectionRule
from trading.protection_settings import read_protection_rule


def seeded_session(tmp_path):
    db = DatabaseManager(f"sqlite:///{tmp_path / 's.db'}")
    scope = db.session_scope()
    session = scope.__enter__()
    Base.metadata.create_all(bind=session.get_bind())
    SettingsRepository(session).initialize_defaults()
    return session


def set_value(session, key, value):
    session.query(Setting).filter_by(key=key).first().value = value
    session.commit()


def test_defaults_are_seeded_and_read(tmp_path):
    assert read_protection_rule(seeded_session(tmp_path)) == ProtectionRule()


def test_read_rule_from_settings(tmp_path):
    session = seeded_session(tmp_path)
    set_value(session, 'protection_trigger_r', '0.7')
    set_value(session, 'trade_protection_enabled', 'false')
    rule = read_protection_rule(session)
    assert rule == ProtectionRule(enabled=False, close_fraction=0.5, trigger_r=0.7, stop_r=0.0)


def test_read_rule_defaults_on_garbage(tmp_path):
    session = seeded_session(tmp_path)
    set_value(session, 'protection_close_fraction', '1.5')
    assert read_protection_rule(session) == ProtectionRule()


def test_stop_at_or_past_trigger_is_rejected(tmp_path):
    session = seeded_session(tmp_path)
    set_value(session, 'protection_stop_r', '0.5')
    assert read_protection_rule(session) == ProtectionRule()


def test_read_rule_defaults_when_session_breaks():
    class Broken:
        def query(self, *a, **k):
            raise RuntimeError('db down')
    assert read_protection_rule(Broken()) == ProtectionRule()


def test_explicit_off_wins_over_bad_numbers(tmp_path):
    session = seeded_session(tmp_path)
    set_value(session, 'trade_protection_enabled', 'false')
    set_value(session, 'protection_stop_r', '0.9')  # past the trigger: invalid
    assert read_protection_rule(session).enabled is False
