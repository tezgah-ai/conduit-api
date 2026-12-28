"""Unit test'lerin ortak altyapısı. Bu dosya insan yoludur; agent'lar değiştiremez."""
import os
from collections.abc import Iterator

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, make_url, text
from sqlalchemy.orm import Session

from conduit.core import security
from conduit.core.database import get_engine, get_session
from conduit.main import app

# Parola hash'i testlerde ucuzdur: gerçek ayar CI süresinin yaklaşık yarısını alıyordu. Ürünün ayarı değişmez.
security._hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


def pytest_configure(config: pytest.Config) -> None:
    """`pytest -n <k>`: her worker kendi veritabanında koşar. Veritabanı, migration'ları uygulanmış ana veritabanının kopyasıdır."""
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    if not worker:
        return
    main = make_url(os.environ["DATABASE_URL"])
    own = main.set(database=f"{main.database}_{worker}")
    admin = create_engine(main.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(1)"))   # aynı kaynaktan aynı anda iki kopya alınamaz
        conn.execute(text(f'DROP DATABASE IF EXISTS "{own.database}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{own.database}" TEMPLATE "{main.database}"'))
        conn.execute(text("SELECT pg_advisory_unlock(1)"))
    admin.dispose()
    os.environ["DATABASE_URL"] = own.render_as_string(hide_password=False)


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
