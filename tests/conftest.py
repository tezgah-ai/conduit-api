"""Unit test'lerin ortak altyapısı. Bu dosya insan yoludur; agent'lar değiştiremez."""
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection
from sqlalchemy.orm import Session

from conduit.core.database import get_engine, get_session
from conduit.main import app


@pytest.fixture
def connection() -> Iterator[Connection]:
    """Testin sonunda geri alınan bir transaction: testler birbirinin verisini görmez."""
    with get_engine().connect() as conn:
        transaction = conn.begin()
        yield conn
        transaction.rollback()


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    with Session(connection, join_transaction_mode="create_savepoint") as s:
        yield s


@pytest.fixture
def client(connection: Connection) -> Iterator[TestClient]:
    def override() -> Iterator[Session]:
        with Session(connection, join_transaction_mode="create_savepoint") as s:
            yield s

    app.dependency_overrides[get_session] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
