import pytest
from pathlib import Path
from unittest.mock import patch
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
def no_telegram_token(monkeypatch):
    monkeypatch.setenv("TELEGRAM_TOKEN", "")


@pytest.fixture
def db_conn(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    conn = get_connection(db_path)
    yield conn
    conn.close()
