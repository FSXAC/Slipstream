import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from db.init import init_db, get_connection


def pytest_addoption(parser):
    parser.addoption(
        '--hardware', action='store_true', default=False,
        help='Run tests that require a physically connected printer',
    )


def pytest_configure(config):
    config.addinivalue_line(
        'markers',
        'hardware: requires a physically connected printer (pass --hardware to enable)',
    )


def pytest_collection_modifyitems(config, items):
    if not config.getoption('--hardware'):
        skip = pytest.mark.skip(reason='requires physical printer — pass --hardware to run')
        for item in items:
            if 'hardware' in item.keywords:
                item.add_marker(skip)



@pytest.fixture(autouse=True)
def _no_real_telegram(monkeypatch):
    """Prevent any test from accidentally sending real Telegram messages.

    evening.py binds Bot at module-level (from telegram import Bot), so we
    must patch the name in that module directly.  The lazy importers
    (morning, notify, digest) re-import telegram.Bot at call-time, so
    patching telegram.Bot covers them.
    """
    def _mock_bot_factory(*a, **kw):
        mock_bot = AsyncMock()
        mock_bot.__aenter__ = AsyncMock(return_value=mock_bot)
        mock_bot.__aexit__ = AsyncMock(return_value=False)
        return mock_bot

    monkeypatch.setattr("telegram.Bot", _mock_bot_factory)
    monkeypatch.setattr("agents.evening.Bot", _mock_bot_factory)

@pytest.fixture
def db_conn(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    conn = get_connection(db_path)
    yield conn
    conn.close()
