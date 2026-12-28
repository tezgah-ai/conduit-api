"""Aynı anda gelen etiket takibi istekleri; takip yazılırken gelen hesap silme."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.user import User

PASSWORD = "jakejake"
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen kullanıcı. Sonda hesabı silinir."""
    username = f"ali-{secrets.token_hex(6)}"
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    data = {"headers": {"Authorization": f"Token {response.json()['user']['token']}"}}
    try:
        with get_engine().connect() as conn:
            data["id"] = conn.execute(select(User.id).where(User.username == username)).scalar_one()
        yield data
    finally:
        _delete_account(data)


def _delete_account(committed):
    return _call("DELETE", "/api/user", headers=committed["headers"], json={"user": {"password": PASSWORD}})


def _follow(committed):
    return _call("POST", "/api/tags/go/follow", headers=committed["headers"])


def _rows(committed):
    from conduit.models.tag_follow import TagFollow

    query = select(func.count()).select_from(TagFollow).where(TagFollow.follower_id == committed["id"])
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


@contextmanager
def _paused(moment, write):
    """`write` ile başlayan ifadeyi ilk çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith(write):
            return
        with lock:
            if reached.is_set():
                return
            reached.set()
        release.wait(15)

    engine = get_engine()
    event.listen(engine, moment, pause)
    try:
        yield reached, release
    finally:
        release.set()
        event.remove(engine, moment, pause)


def _interleave(moment, write, first_request, second_request):
    """İlk request `write` ifadesindeyken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, write) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"beklenen kayıt yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _follow_write():
    from conduit.models.tag_follow import TagFollow

    return f"INSERT INTO {TagFollow.__tablename__}".upper()


@MOMENTS
def test_concurrent_follow_requests_create_one_row(committed, record_property, moment):
    record_property("wi", "add-tag-following#1.3")

    first, second = _interleave(moment, _follow_write(), lambda: _follow(committed), lambda: _follow(committed))

    for response in (first, second):
        assert response.status_code == 200, response.text
        assert response.json() == {"tag": {"name": "go", "following": True}}
    assert _rows(committed) == 1


@MOMENTS
def test_account_deleted_while_follow_is_written_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-tag-following#1.3")

    followed, deleted = _interleave(
        moment, _follow_write(), lambda: _follow(committed), lambda: _delete_account(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert followed.status_code in (200, 401), followed.text
    assert _rows(committed) == 0


@MOMENTS
def test_follow_arriving_during_account_deletion_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-tag-following#1.3")

    deleted, followed = _interleave(
        moment, "DELETE FROM USERS", lambda: _delete_account(committed), lambda: _follow(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert followed.status_code in (200, 401), followed.text
    assert _rows(committed) == 0
