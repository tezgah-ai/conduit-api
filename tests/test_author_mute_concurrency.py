"""Aynı anda gelen sessize alma ve geri açma istekleri; o sırada silinen hesap."""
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


def _delete_account(user):
    return _call("DELETE", "/api/user", headers=user["headers"], json={"user": {"password": PASSWORD}})


@pytest.fixture
def committed():
    """Gerçekten commit edilen iki kullanıcı: `ali` ve `veli`. Sonda hesapları silinir."""
    data = {}
    try:
        for key in ("ali", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            headers = {"Authorization": f"Token {response.json()['user']['token']}"}
            data[key] = {"username": username, "headers": headers}
            with get_engine().connect() as conn:
                data[key]["id"] = conn.execute(select(User.id).where(User.username == username)).scalar_one()
        yield data
    finally:
        for user in data.values():
            _delete_account(user)


def _request(committed, method="POST"):
    """`ali`nin `veli` için sessize alma (`POST`) ya da geri açma (`DELETE`) isteği."""
    path = f"/api/profiles/{committed['veli']['username']}/mute"
    return lambda: _call(method, path, headers=committed["ali"]["headers"])


def _rows(committed):
    from conduit.models.author_mute import AuthorMute

    query = select(func.count()).select_from(AuthorMute).where(AuthorMute.muter_id == committed["ali"]["id"])
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


def _write(operation):
    """`operation`: `INSERT INTO` ya da `DELETE FROM`."""
    from conduit.models.author_mute import AuthorMute

    return f"{operation} {AuthorMute.__tablename__}".upper()


@contextmanager
def _paused(moment, write):
    """`write` içeren ifadeyi ilk çalıştıran request'i `release` set edilene kadar bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if write not in statement.upper():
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


@MOMENTS
def test_concurrent_mutes_create_one_row(committed, record_property, moment):
    record_property("wi", "add-author-muting#1.2")

    first, second = _interleave(moment, _write("INSERT INTO"), _request(committed), _request(committed))

    for response in (first, second):
        assert response.status_code == 200, response.text
        assert response.json()["profile"]["muted"] is True
    assert _rows(committed) == 1


@MOMENTS
def test_concurrent_unmutes_both_succeed(committed, record_property, moment):
    record_property("wi", "add-author-muting#1.2")
    assert _request(committed)().status_code == 200
    unmute = _request(committed, "DELETE")

    first, second = _interleave(moment, _write("DELETE FROM"), unmute, unmute)

    for response in (first, second):
        assert response.status_code == 200, response.text
        assert response.json()["profile"]["muted"] is False
    assert _rows(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("deleted", "statuses"), [("ali", (200, 401)), ("veli", (200, 404))], ids=["muter", "muted"])
def test_account_deleted_while_mute_is_written_gives_no_server_error(
    committed, record_property, moment, deleted, statuses
):
    record_property("wi", "add-author-muting#1.2")

    muted, deletion = _interleave(
        moment, _write("INSERT INTO"), _request(committed), lambda: _delete_account(committed[deleted])
    )

    assert deletion.status_code == 204, deletion.text
    assert muted.status_code in statuses, muted.text
    assert _rows(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("deleted", "statuses"), [("ali", (200, 401)), ("veli", (200, 404))], ids=["muter", "muted"])
def test_mute_arriving_during_account_deletion_gives_no_server_error(
    committed, record_property, moment, deleted, statuses
):
    record_property("wi", "add-author-muting#1.2")
    # Tablo henüz yokken bu test, istek gönderilmeden burada başarısız olur.
    assert _rows(committed) == 0

    deletion, muted = _interleave(
        moment, "DELETE FROM USERS", lambda: _delete_account(committed[deleted]), _request(committed)
    )

    assert deletion.status_code == 204, deletion.text
    assert muted.status_code in statuses, muted.text
    assert _rows(committed) == 0
