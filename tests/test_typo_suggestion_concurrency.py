"""Aynı anda gelen öneri istekleri ve öneri yazılırken silinen makale ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from conduit.core.database import get_engine
from conduit.main import app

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
    """Gerçekten commit edilen veri: `writer`ın makalesi ve `ali`. Sonda hesaplar silinir."""
    data = {"headers": {}}
    try:
        for key in ("writer", "ali"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            data["headers"][key] = {"Authorization": f"Token {response.json()['user']['token']}"}
        article = {"title": f"typo {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["headers"]["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        data["suggestions"] = f"/api/articles/{data['slug']}/suggestions"
        yield data
    finally:
        for headers in data["headers"].values():
            _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _paused(moment, operation):
    """Öneri tablosuna ilk `operation` yazmasını yapan request'i `release` set edilene kadar bekletir."""
    from conduit.models.typo_suggestion import TypoSuggestion

    write = f"{operation} {TypoSuggestion.__tablename__}".upper()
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


def _interleave(moment, operation, first_request, second_request):
    """İlk request öneriyi yazarken ikincisini başlatır; iki sonucu döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, operation) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"öneri yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _send_request(committed):
    headers = committed["headers"]["ali"]
    payload = {"suggestion": {"original": "Herkez", "correction": "Herkes"}}
    return lambda: _call("POST", committed["suggestions"], headers=headers, json=payload)


def _answer_request(committed, suggestion_id, status):
    path = f"{committed['suggestions']}/{suggestion_id}"
    headers = committed["headers"]["writer"]
    return lambda: _call("PUT", path, headers=headers, json={"suggestion": {"status": status}})


def _sent(committed):
    response = _send_request(committed)()
    assert response.status_code == 201, response.text
    return response.json()["suggestion"]["id"]


def _article_id(committed):
    from conduit.models.article import Article

    with get_engine().connect() as conn:
        return conn.execute(select(Article.id).where(Article.slug == committed["slug"])).scalar_one()


def _rows(article_id):
    from conduit.models.typo_suggestion import TypoSuggestion

    query = select(func.count()).select_from(TypoSuggestion).where(TypoSuggestion.article_id == article_id)
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


def _notifications(committed, who):
    response = _call("GET", "/api/notifications", headers=committed["headers"][who])
    assert response.status_code == 200
    return response.json()["notifications"]


def _delete_account(committed, who):
    headers = committed["headers"][who]
    return lambda: _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


def _delete_article_permanently(committed):
    headers = committed["headers"]["writer"]

    def run():
        trashed = _call("DELETE", f"/api/articles/{committed['slug']}", headers=headers)
        assert trashed.status_code == 204, trashed.text
        return _call("DELETE", f"/api/user/deleted-articles/{committed['slug']}", headers=headers)

    return run


@MOMENTS
def test_same_suggestion_sent_twice_saves_one(committed, record_property, moment):
    record_property("wi", "add-typo-suggestions#1.4")

    responses = _interleave(moment, "INSERT INTO", _send_request(committed), _send_request(committed))

    created, rejected = sorted(responses, key=lambda response: response.status_code)
    assert (created.status_code, rejected.status_code) == (201, 422), rejected.text
    assert rejected.json() == {"errors": {"suggestion": ["already exists"]}}
    assert _rows(_article_id(committed)) == 1
    assert [item["type"] for item in _notifications(committed, "writer")] == ["suggestion"]


@MOMENTS
def test_two_different_answers_accept_one_and_notify_once(committed, record_property, moment):
    record_property("wi", "add-typo-suggestions#1.4")
    suggestion_id = _sent(committed)

    responses = _interleave(
        moment,
        "UPDATE",
        _answer_request(committed, suggestion_id, "fixed"),
        _answer_request(committed, suggestion_id, "declined"),
    )

    accepted, rejected = sorted(responses, key=lambda response: response.status_code)
    assert (accepted.status_code, rejected.status_code) == (200, 422), rejected.text
    assert rejected.json() == {"errors": {"suggestion": ["already answered"]}}
    status = accepted.json()["suggestion"]["status"]
    listed = _call("GET", committed["suggestions"], headers=committed["headers"]["writer"])
    assert [item["status"] for item in listed.json()["suggestions"]] == [status]
    assert [item["type"] for item in _notifications(committed, "ali")] == [f"suggestion_{status}"]


@MOMENTS
def test_same_answer_sent_twice_notifies_once(committed, record_property, moment):
    record_property("wi", "add-typo-suggestions#1.4")
    suggestion_id = _sent(committed)
    answer = _answer_request(committed, suggestion_id, "fixed")

    first, second = _interleave(moment, "UPDATE", answer, answer)

    assert (first.status_code, second.status_code) == (200, 200), second.text
    assert [item["type"] for item in _notifications(committed, "ali")] == ["suggestion_fixed"]


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("ali", 401), ("writer", 404)], ids=["sender", "author"])
def test_account_deleted_while_suggestion_is_written(committed, record_property, moment, who, gone):
    record_property("wi", "add-typo-suggestions#1.4")
    article_id = _article_id(committed)

    written, deleted = _interleave(moment, "INSERT INTO", _send_request(committed), _delete_account(committed, who))

    assert deleted.status_code == 204, deleted.text
    assert written.status_code in (201, gone), written.text
    assert _rows(article_id) == 0
    if who == "ali":
        assert _notifications(committed, "writer") == []


@MOMENTS
def test_article_deleted_while_suggestion_is_written(committed, record_property, moment):
    record_property("wi", "add-typo-suggestions#1.4")
    article_id = _article_id(committed)

    written, deleted = _interleave(
        moment, "INSERT INTO", _send_request(committed), _delete_article_permanently(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert written.status_code in (201, 404), written.text
    assert _rows(article_id) == 0
    assert _notifications(committed, "writer") == []


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("ali", 404), ("writer", 401)], ids=["sender", "author"])
def test_account_deleted_while_answer_is_written(committed, record_property, moment, who, gone):
    record_property("wi", "add-typo-suggestions#1.4")
    suggestion_id = _sent(committed)
    article_id = _article_id(committed)

    answered, deleted = _interleave(
        moment, "UPDATE", _answer_request(committed, suggestion_id, "fixed"), _delete_account(committed, who)
    )

    assert deleted.status_code == 204, deleted.text
    assert answered.status_code in (200, gone), answered.text
    assert _rows(article_id) == 0


@MOMENTS
def test_article_deleted_while_answer_is_written(committed, record_property, moment):
    record_property("wi", "add-typo-suggestions#1.4")
    suggestion_id = _sent(committed)
    article_id = _article_id(committed)

    answered, deleted = _interleave(
        moment, "UPDATE", _answer_request(committed, suggestion_id, "fixed"), _delete_article_permanently(committed)
    )

    assert deleted.status_code == 204, deleted.text
    assert answered.status_code in (200, 404), answered.text
    assert _rows(article_id) == 0
    assert _notifications(committed, "ali") == []
