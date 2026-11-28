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
