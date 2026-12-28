"""Aynı anda gelen seri takibi istekleri; takip yazılırken gelen engelleme ve hesap silme."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, or_, select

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
    """Gerçekten commit edilen veri: seri yazarı `writer` ve okuyucu `ali`. Sonda hesaplar silinir."""
    data = {}
    try:
        for key in ("writer", "ali"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            headers = {"Authorization": f"Token {response.json()['user']['token']}"}
            with get_engine().connect() as conn:
                user_id = conn.execute(select(User.id).where(User.username == username)).scalar_one()
            data[key] = {"username": username, "headers": headers, "id": user_id}
        article = {"title": f"seri {secrets.token_hex(6)}", "description": "d", "body": "b", "series": "Go"}
        response = _call("POST", "/api/articles", headers=data["writer"]["headers"], json={"article": article})
        assert response.status_code == 201
        data["path"] = f"/api/articles/{response.json()['article']['slug']}/series/follow"
        yield data
    finally:
        for key in ("writer", "ali"):
            if key in data:
                _delete_account(data, key)


def _delete_account(committed, who):
    return _call("DELETE", "/api/user", headers=committed[who]["headers"], json={"user": {"password": PASSWORD}})


def _follow(committed):
    return _call("POST", committed["path"], headers=committed["ali"]["headers"])


def _block(committed, blocker):
    blocked = "ali" if blocker == "writer" else "writer"
    path = f"/api/profiles/{committed[blocked]['username']}/block"
    return _call("POST", path, headers=committed[blocker]["headers"])


def _rows(committed):
    from conduit.models.series_follow import SeriesFollow

    ids = [committed["writer"]["id"], committed["ali"]["id"]]
    query = (
        select(func.count())
        .select_from(SeriesFollow)
        .where(or_(SeriesFollow.follower_id.in_(ids), SeriesFollow.author_id.in_(ids)))
    )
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
    from conduit.models.series_follow import SeriesFollow

    return f"INSERT INTO {SeriesFollow.__tablename__}".upper()


@MOMENTS
def test_concurrent_follow_requests_create_one_row(committed, record_property, moment):
    record_property("wi", "add-series-follow-notifications#1.6")

    first, second = _interleave(moment, _follow_write(), lambda: _follow(committed), lambda: _follow(committed))

    for response in (first, second):
        assert response.status_code == 200, response.text
        assert response.json() == {"series": {"following": True}}
    assert _rows(committed) == 1


@MOMENTS
@pytest.mark.parametrize("blocker", ["writer", "ali"])
def test_block_arriving_during_follow_leaves_no_follow(committed, record_property, moment, blocker):
    record_property("wi", "add-series-follow-notifications#1.6")

    followed, blocked = _interleave(
        moment, _follow_write(), lambda: _follow(committed), lambda: _block(committed, blocker)
    )

    assert blocked.status_code == 200, blocked.text
    assert followed.status_code in (200, 403), followed.text
    assert _rows(committed) == 0


@MOMENTS
@pytest.mark.parametrize("blocker", ["writer", "ali"])
def test_follow_arriving_during_block_leaves_no_follow(committed, record_property, moment, blocker):
    record_property("wi", "add-series-follow-notifications#1.6")

    blocked, followed = _interleave(
        moment, "INSERT INTO BLOCKS", lambda: _block(committed, blocker), lambda: _follow(committed)
    )

    assert blocked.status_code == 200, blocked.text
    assert followed.status_code in (200, 403), followed.text
    assert _rows(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("ali", 401), ("writer", 404)], ids=["follower", "author"])
def test_account_deleted_while_follow_is_written_gives_no_server_error(committed, record_property, moment, who, gone):
    record_property("wi", "add-series-follow-notifications#1.6")

    followed, deleted = _interleave(
        moment, _follow_write(), lambda: _follow(committed), lambda: _delete_account(committed, who)
    )

    assert deleted.status_code == 204, deleted.text
    assert followed.status_code in (200, gone), followed.text
    assert _rows(committed) == 0


def test_series_author_with_followers_can_delete_account(committed, record_property):
    record_property("wi", "add-series-follow-notifications#1.6")
    assert _follow(committed).status_code == 200

    response = _delete_account(committed, "writer")

    assert response.status_code == 204, response.text
    assert _rows(committed) == 0
