"""Aynı anda gelen susturma ve takip istekleri; yarıda kalan yazma; susturma yazılırken gelen hesap silme."""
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


def _post(committed, action):
    """`action`: `mute` ya da `follow`."""
    return _call("POST", f"/api/tags/go/{action}", headers=committed["headers"])


def _mute_rows(committed):
    from conduit.models.tag_mute import TagMute

    query = select(func.count()).select_from(TagMute).where(TagMute.user_id == committed["id"])
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


def _follow_rows(committed):
    from conduit.models.tag_follow import TagFollow

    query = select(func.count()).select_from(TagFollow).where(TagFollow.follower_id == committed["id"])
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


def _table(action):
    if action == "mute":
        from conduit.models.tag_mute import TagMute

        return TagMute.__tablename__
    from conduit.models.tag_follow import TagFollow

    return TagFollow.__tablename__


def _insert(action):
    return f"INSERT INTO {_table(action)}".upper()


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
def test_concurrent_mute_requests_create_one_row(committed, record_property, moment):
    record_property("wi", "add-tag-muting#1.2")

    first, second = _interleave(
        moment, _insert("mute"), lambda: _post(committed, "mute"), lambda: _post(committed, "mute")
    )

    for response in (first, second):
        assert response.status_code == 200, response.text
        assert response.json() == {"tag": {"name": "go", "muted": True}}
    assert _mute_rows(committed) == 1


@MOMENTS
@pytest.mark.parametrize(
    ("first_action", "second_action"), [("follow", "mute"), ("mute", "follow")], ids=["follow-first", "mute-first"]
)
def test_concurrent_follow_and_mute_never_keep_both(committed, record_property, moment, first_action, second_action):
    record_property("wi", "add-tag-muting#1.3")

    first, second = _interleave(
        moment,
        _insert(first_action),
        lambda: _post(committed, first_action),
        lambda: _post(committed, second_action),
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert _follow_rows(committed) + _mute_rows(committed) == 1


@contextmanager
def _failing(write):
    """`write` içeren ifade çalışmadan hata verir; `failed` hatanın üretildiğini gösterir."""
    failed = threading.Event()

    def fail(conn, cursor, statement, parameters, context, executemany):
        if write in statement.upper():
            failed.set()
            raise RuntimeError("yazma başarısız")

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", fail)
    try:
        yield failed
    finally:
        event.remove(engine, "before_cursor_execute", fail)


@pytest.mark.parametrize(
    ("existing", "action", "failing_write"),
    [
        ("follow", "mute", "insert"),
        ("follow", "mute", "delete"),
        ("mute", "follow", "insert"),
        ("mute", "follow", "delete"),
    ],
    ids=["mute-insert", "mute-unfollow", "follow-insert", "follow-unmute"],
)
def test_failed_write_leaves_previous_state(committed, record_property, existing, action, failing_write):
    record_property("wi", "add-tag-muting#1.3")
    assert _post(committed, existing).status_code == 200
    write = _insert(action) if failing_write == "insert" else f"DELETE FROM {_table(existing)}".upper()

    with _failing(write) as failed:
        response = _post(committed, action)

    assert failed.is_set(), f"beklenen yazma yapılmadı: {response.status_code}"
    assert response.status_code == 500
    expected = (1, 0) if existing == "follow" else (0, 1)
    assert (_follow_rows(committed), _mute_rows(committed)) == expected


@MOMENTS
def test_account_deleted_while_mute_is_written_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-tag-muting#1.2")

    muted, deleted = _interleave(
        moment, _insert("mute"), lambda: _post(committed, "mute"), lambda: _delete_account(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert muted.status_code in (200, 401), muted.text
    assert _mute_rows(committed) == 0


@MOMENTS
def test_mute_arriving_during_account_deletion_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-tag-muting#1.2")

    deleted, muted = _interleave(
        moment, "DELETE FROM USERS", lambda: _delete_account(committed), lambda: _post(committed, "mute")
    )

    assert deleted.status_code == 204, deleted.text
    assert muted.status_code in (200, 401), muted.text
    assert _mute_rows(committed) == 0
