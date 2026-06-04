import pytest
from pathlib import Path
from db.init import init_db, get_connection


@pytest.fixture
def db_conn(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    conn = get_connection(db_path)
    yield conn
    conn.close()
