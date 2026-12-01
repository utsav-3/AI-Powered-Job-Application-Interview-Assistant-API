import pytest

from config import Settings
from tests.conftest import resolve_test_db_url


def test_guard_rejects_missing():
    s = Settings(database_url="postgresql://x/a", test_database_url=None, gemini_api_key=None)
    with pytest.raises(RuntimeError, match="TEST_DATABASE_URL is not configured"):
        resolve_test_db_url(s)


def test_guard_rejects_same_as_live():
    s = Settings(database_url="postgresql://x/a", test_database_url="postgresql://x/a", gemini_api_key=None)
    with pytest.raises(RuntimeError, match="must differ"):
        resolve_test_db_url(s)


def _s(live, test):
    return Settings(database_url=live, test_database_url=test, gemini_api_key=None)


def test_guard_rejects_driver_prefix_difference():
    with pytest.raises(RuntimeError, match="must differ"):
        resolve_test_db_url(
            _s("postgresql://u:p@h:5432/db_test", "postgresql+psycopg2://u:p@h:5432/db_test")
        )


def test_guard_rejects_localhost_alias():
    with pytest.raises(RuntimeError, match="must differ"):
        resolve_test_db_url(
            _s("postgresql://u:p@localhost:5432/x_test", "postgresql://u:p@127.0.0.1/x_test")
        )


def test_guard_rejects_non_test_name():
    with pytest.raises(RuntimeError, match="must end with _test"):
        resolve_test_db_url(_s("postgresql://u:p@h/live", "postgresql://u:p@h/scratch"))


def test_guard_accepts_valid():
    url = "postgresql://u:p@h/live_test"
    assert resolve_test_db_url(_s("postgresql://u:p@h/live", url)) == url


def test_session_local_is_bound_to_test_db(test_engine):
    import database

    assert database.SessionLocal().get_bind().url.database == test_engine.url.database
    assert database.engine is test_engine


def test_engine_fixture_is_autouse():
    import database

    with database.SessionLocal() as s:
        assert s.get_bind().url.database.endswith("_test")
