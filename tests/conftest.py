import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from config import Settings, load_settings


def resolve_test_db_url(settings: Settings) -> str:
    if not settings.test_database_url:
        raise RuntimeError("TEST_DATABASE_URL is not configured")
    if settings.test_database_url == settings.database_url:
        raise RuntimeError("TEST_DATABASE_URL must differ from DATABASE_URL")
    return settings.test_database_url


@pytest.fixture(scope="session")
def test_engine():
    url = resolve_test_db_url(load_settings())
    cfg = Config("alembic.ini")
    # set_main_option runs ConfigParser interpolation, so escape '%'
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    engine = create_engine(url)
    yield engine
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
    from database import get_db

    def override():
        yield db_session

    main.app.dependency_overrides[get_db] = override
    try:
        with TestClient(main.app) as c:
            yield c
    finally:
        main.app.dependency_overrides.clear()
