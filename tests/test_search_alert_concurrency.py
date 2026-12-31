"""`search` bildirimi: transaction bütünlüğü ve yayım ya da ayar isteği sırasında gelen silmeler."""
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, update

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.article import Article

PASSWORD = "jakejake"
URL = "/api/user/saved-searches"
NOT_FOUND = {"errors": {"savedSearch": ["not found"]}}
FUTURE = "2099-01-15T12:30:00Z"
# Yayım sırasında kayıtlı aramaları okuyan ilk ifade: eşleştirme.
MATCHING = r"\bsaved_searches\b"
# `before`: ifade henüz çalışmamıştır. `after`: çalışmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)
WAYS = pytest.mark.parametrize("way", ["direct", "draft", "scheduled"])


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: `writer`, `veli` ve bildirimi açık araması olan `ali`. Sonda hesaplar silinir."""
    data = {"word": f"u{secrets.token_hex(6)}"}
    users = []
    try:
        for key in ("writer", "ali", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            headers = {"Authorization": f"Token {response.json()['user']['token']}"}
            users.append(headers)
            data[key] = {"username": username, "headers": headers}
        body = {"savedSearch": {"name": "arama", "q": data["word"]}}
        created = _call("POST", URL, headers=data["ali"]["headers"], json=body)
        assert created.status_code == 201
        data["search"] = created.json()["savedSearch"]["id"]
        yield data
    finally:
        for headers in users:
            _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


def _set_request(committed, notify=True):
    path = f"{URL}/{committed['search']}/notification"
    body = {"savedSearch": {"notify": notify}}
    return lambda: _call("PUT", path, headers=committed["ali"]["headers"], json=body)


def _turn_on(committed):
    response = _set_request(committed)()
    assert response.status_code == 200, response.text


def _delete_search_request(committed):
    return lambda: _call("DELETE", f"{URL}/{committed['search']}", headers=committed["ali"]["headers"])


def _post(committed, **fields):
    article = {"title": committed["word"], "description": "d", "body": "b", **fields}
    return _call("POST", "/api/articles", headers=committed["writer"]["headers"], json={"article": article})


def _publishing(committed, way):
    """Makaleyi `way` yoluyla yayımlayan request'i hazırlar."""
    if way == "direct":
        return lambda: _post(committed)
    response = _post(committed, **({"draft": True} if way == "draft" else {"publishAt": FUTURE}))
    assert response.status_code == 201
    slug = response.json()["article"]["slug"]
    if way == "draft":
        headers = committed["writer"]["headers"]
        return lambda: _call("PUT", f"/api/articles/{slug}", headers=headers, json={"article": {"draft": False}})
    with get_engine().begin() as conn:
        conn.execute(update(Article).where(Article.slug == slug).values(publish_at=datetime.now(UTC)))
    return lambda: _call("GET", "/api/notifications", headers=committed["veli"]["headers"])


def _types(committed, who="ali"):
    response = _call("GET", "/api/notifications", headers=committed[who]["headers"])
    assert response.status_code == 200
    return [item["type"] for item in response.json()["notifications"]]


def _published_count(committed):
    response = _call("GET", "/api/articles", params={"author": committed["writer"]["username"]})
    assert response.status_code == 200
    return response.json()["articlesCount"]


@contextmanager
def _paused(moment, pattern):
    """`pattern` ile eşleşen ilk SQL ifadesini çalıştıran request'i `release` set edilene kadar bekletir."""
    matcher = re.compile(pattern, re.IGNORECASE)
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not matcher.search(statement):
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


def _interleave(moment, pattern, first_request, second_request):
    """İlk request eşleşen ifadede beklerken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, pattern) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"beklenen SQL ifadesi çalışmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


@contextmanager
def _failing_matching():
    def fail(conn, cursor, statement, parameters, context, executemany):
        if re.search(MATCHING, statement, re.IGNORECASE):
            raise RuntimeError("arama eşleştirilemedi")

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", fail)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", fail)


@pytest.mark.parametrize("way", ["direct", "draft"])
def test_failed_matching_rolls_back_publishing_and_follower_notification(committed, record_property, way):
    record_property("wi", "add-saved-search-alerts#1.4")
    _turn_on(committed)
    path = f"/api/profiles/{committed['writer']['username']}/follow"
    assert _call("POST", path, headers=committed["veli"]["headers"]).status_code == 200
    publish = _publishing(committed, way)

    with _failing_matching():
        response = publish()

    assert response.status_code == 500
    assert _published_count(committed) == 0
    assert _types(committed, "veli") == []
    assert _types(committed) == []


@MOMENTS
@WAYS
def test_search_deleted_during_publishing_gives_no_server_error(committed, record_property, moment, way):
    record_property("wi", "add-saved-search-alerts#1.6")
    _turn_on(committed)

    published, deleted = _interleave(
        moment, MATCHING, _publishing(committed, way), _delete_search_request(committed)
    )

    assert published.status_code in (200, 201), published.text
    assert deleted.status_code == 204, deleted.text
    assert _published_count(committed) == 1
    assert _types(committed) in ([], ["search"])


@MOMENTS
@WAYS
def test_recipient_deleted_during_publishing_gives_no_server_error(committed, record_property, moment, way):
    record_property("wi", "add-saved-search-alerts#1.6")
    _turn_on(committed)
    headers = committed["ali"]["headers"]

    published, deleted = _interleave(
        moment,
        MATCHING,
        _publishing(committed, way),
        lambda: _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}}),
    )

    assert published.status_code in (200, 201), published.text
    assert deleted.status_code == 204, deleted.text
    assert _published_count(committed) == 1


@MOMENTS
def test_search_deleted_while_setting_is_changed_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-saved-search-alerts#1.6")

    changed, deleted = _interleave(
        moment, r"\bUPDATE saved_searches\b", _set_request(committed), _delete_search_request(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert changed.status_code in (200, 404), changed.text


def test_setting_of_a_search_being_deleted_is_not_found(committed, record_property):
    record_property("wi", "add-saved-search-alerts#1.6")

    deleted, changed = _interleave(
        "after_cursor_execute",
        r"\bDELETE FROM saved_searches\b",
        _delete_search_request(committed),
        _set_request(committed),
    )

    assert deleted.status_code == 204
    assert changed.status_code == 404, changed.text
    assert changed.json() == NOT_FOUND
