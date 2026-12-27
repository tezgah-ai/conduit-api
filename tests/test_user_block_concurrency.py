"""Aynı anda gelen engelleme ve takip istekleri; engellemenin tek transaction olması."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)
BLOCK_WRITE = "INSERT INTO BLOCKS"
FOLLOW_WRITE = "INSERT INTO FOLLOWS"


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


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
        yield data
    finally:
        for user in data.values():
            _call("DELETE", "/api/user", headers=user["headers"], json={"user": {"password": PASSWORD}})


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


def _request(committed, actor, target, action, method="POST"):
    path = f"/api/profiles/{committed[target]['username']}/{action}"
    return lambda: _call(method, path, headers=committed[actor]["headers"])


def _profile(committed, viewer, target):
    response = _call("GET", f"/api/profiles/{committed[target]['username']}", headers=committed[viewer]["headers"])
    assert response.status_code == 200
    return response.json()["profile"]


def _notifications_count(committed, user):
    response = _call("GET", "/api/notifications", headers=committed[user]["headers"])
    assert response.status_code == 200
    return response.json()["notificationsCount"]


def _assert_blocked_without_follow(committed, follower, followed):
    assert _profile(committed, "ali", "veli")["blocking"] is True
    after = _profile(committed, follower, followed)
    assert after["following"] is False
    assert after["followersCount"] == 0
    assert _notifications_count(committed, followed) == 0


@MOMENTS
def test_concurrent_blocks_of_same_user_both_succeed(committed, record_property, moment):
    record_property("wi", "add-user-blocking#1.4")
    block = _request(committed, "ali", "veli", "block")

    first, second = _interleave(moment, BLOCK_WRITE, block, block)

    assert first.status_code == 200
    assert second.status_code == 200
    assert _profile(committed, "ali", "veli")["blocking"] is True


@MOMENTS
def test_concurrent_mutual_blocks_both_succeed(committed, record_property, moment):
    record_property("wi", "add-user-blocking#1.4")

    first, second = _interleave(
        moment,
        BLOCK_WRITE,
        _request(committed, "ali", "veli", "block"),
        _request(committed, "veli", "ali", "block"),
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert _profile(committed, "ali", "veli")["blocking"] is True
    assert _profile(committed, "veli", "ali")["blocking"] is True


@MOMENTS
@pytest.mark.parametrize(("follower", "followed"), [("ali", "veli"), ("veli", "ali")], ids=["blocker", "blocked"])
def test_follow_arriving_during_block_leaves_no_follow(committed, record_property, moment, follower, followed):
    record_property("wi", "add-user-blocking#1.4")

    blocked, followed_response = _interleave(
        moment,
        BLOCK_WRITE,
        _request(committed, "ali", "veli", "block"),
        _request(committed, follower, followed, "follow"),
    )

    assert blocked.status_code == 200
    assert followed_response.status_code in (200, 403)
    _assert_blocked_without_follow(committed, follower, followed)


@MOMENTS
@pytest.mark.parametrize(("follower", "followed"), [("ali", "veli"), ("veli", "ali")], ids=["blocker", "blocked"])
def test_block_arriving_during_follow_leaves_no_follow(committed, record_property, moment, follower, followed):
    record_property("wi", "add-user-blocking#1.4")

    followed_response, blocked = _interleave(
        moment,
        FOLLOW_WRITE,
        _request(committed, follower, followed, "follow"),
        _request(committed, "ali", "veli", "block"),
    )

    assert blocked.status_code == 200
    assert followed_response.status_code in (200, 403)
    _assert_blocked_without_follow(committed, follower, followed)


def test_failed_block_changes_nothing(committed, record_property):
    """Takip bildirimi silinemezse engel kaydı ve takip silme de geri alınır."""
    record_property("wi", "add-user-blocking#1.3")
    assert _request(committed, "veli", "ali", "follow")().status_code == 200

    def fail(conn, cursor, statement, parameters, context, executemany):
        upper = statement.upper()
        if "DELETE" in upper and "NOTIFICATIONS" in upper:
            raise RuntimeError("bildirim silinemedi")

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", fail)
    try:
        response = _request(committed, "ali", "veli", "block")()
    finally:
        event.remove(engine, "before_cursor_execute", fail)

    assert response.status_code == 500
    assert _profile(committed, "ali", "veli")["blocking"] is False
    assert _profile(committed, "veli", "ali")["following"] is True
    assert _notifications_count(committed, "ali") == 1
