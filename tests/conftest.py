import contextlib

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from config import Settings, load_settings


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", ""}


def _identity(url):
    host = (url.host or "").lower()
    if host in _LOCAL_HOSTS:
        host = "localhost"
    return (host, url.port or 5432, url.database)


def resolve_test_db_url(settings: Settings) -> str:
    if not settings.test_database_url:
        raise RuntimeError("TEST_DATABASE_URL is not configured")
    test_url = make_url(settings.test_database_url)
    if settings.database_url:
        live_url = make_url(settings.database_url)
        if _identity(test_url) == _identity(live_url):
            raise RuntimeError("TEST_DATABASE_URL must differ from DATABASE_URL")
    if not (test_url.database or "").endswith("_test"):
        raise RuntimeError("TEST_DATABASE_URL database name must end with _test")
    return settings.test_database_url


@pytest.fixture(scope="session", autouse=True)
def test_engine():
    import database

    url = resolve_test_db_url(load_settings())
    cfg = Config("alembic.ini")
    # set_main_option runs ConfigParser interpolation, so escape '%'
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    # Route any code path that bypasses the get_db override (e.g. background
    # tasks using SessionLocal directly) to the test DB, never the live one.
    live_engine = database.engine
    database.engine = engine
    database.SessionLocal.configure(bind=engine)
    try:
        yield engine
    finally:
        database.engine = live_engine
        database.SessionLocal.configure(bind=live_engine)
        engine.dispose()


@pytest.fixture()
def db_session(test_engine):
    connection = test_engine.connect()
    trans = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        trans.rollback()
        connection.close()


@pytest.fixture()
def client(db_session):
    import main
    from database import get_db, get_session_factory

    def override():
        yield db_session

    main.app.dependency_overrides[get_db] = override
    main.app.dependency_overrides[get_session_factory] = (
        lambda: lambda: contextlib.nullcontext(db_session)
    )
    try:
        with TestClient(main.app) as c:
            yield c
    finally:
        main.app.dependency_overrides.clear()
