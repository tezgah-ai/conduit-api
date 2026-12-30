"""Aynı anda gelen öneri istekleri ve öneri sürerken takip bırakma, engelleme, hesap silme."""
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
CHANGE = "add-article-recommendations"
NOT_FOLLOWER = {"errors": {"recipient": ["not a follower"]}}
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _register(username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: gönderen, iki takipçisi ve altı makalesi. Sonda hesaplar silinir."""
    suffix = secrets.token_hex(6)
    names = {role: f"rc-{role}-{suffix}" for role in ("sender", "first", "second")}
    data = {"names": names}
    try:
        for role, username in names.items():
            data[role] = _register(username)
        for role in ("first", "second"):
            response = _call("POST", f"/api/profiles/{names['sender']}/follow", headers=data[role])
            assert response.status_code == 200
        data["slugs"] = []
        for number in range(6):
            article = {"title": f"Makale {suffix} {number}", "description": "d", "body": "b"}
            response = _call("POST", "/api/articles", headers=data["sender"], json={"article": article})
            assert response.status_code == 201
            data["slugs"].append(response.json()["article"]["slug"])
        yield data
    finally:
        for role in names:
            if role in data:
                _delete_account(data[role])


@contextmanager
def _paused(moment, write):
    """`write` ile başlayan ilk cümleyi çalıştıran request'i `release` set edilene kadar bekletir."""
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
    """İlk request yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, write) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"yazma yapılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _recommendation(committed, article, recipient="first"):
    path = f"/api/articles/{committed['slugs'][article]}/recommendations"
    payload = {"recommendation": {"recipient": committed["names"][recipient]}}
    return lambda: _call("POST", path, headers=committed["sender"], json=payload)


def _recommended_count(headers):
    response = _call("GET", "/api/notifications", headers=headers)
    assert response.status_code == 200
    return sum(item["type"] == "recommendation" for item in response.json()["notifications"])


def _assert_accepted_or_not_follower(response):
    assert response.status_code in (201, 422), response.text
    if response.status_code == 422:
        assert response.json() == NOT_FOLLOWER


def _assert_accepted_or_refused_by_sender_deletion(response):
    """Silinen oturum (401), silinen makale (404), silinen takip (422) ya da silmeden önce kabul (201)."""
    refusals = {
        401: {"errors": {"token": ["is invalid"]}},
        404: {"errors": {"article": ["not found"]}},
        422: NOT_FOLLOWER,
    }
    assert response.status_code in (201, *refusals), response.text
    if response.status_code != 201:
        assert response.json() == refusals[response.status_code]


@MOMENTS
def test_concurrent_same_recommendation_is_accepted_once(committed, record_property, moment):
    record_property("wi", f"{CHANGE}#1.4")

    responses = _interleave(moment, "INSERT INTO ", _recommendation(committed, 0), _recommendation(committed, 0))

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == {"errors": {"recommendation": ["already sent"]}}
    assert _recommended_count(committed["first"]) == 1


@MOMENTS
@pytest.mark.parametrize("recipient", ["first", "second"], ids=["other-recipient", "same-recipient"])
def test_concurrent_recommendations_cannot_pass_daily_limit(committed, record_property, moment, recipient):
    record_property("wi", f"{CHANGE}#1.4")
    pairs = [(article, recipient) for article in range(5) for recipient in ("first", "second")]
    for article, recipient in pairs[:9]:
        assert _recommendation(committed, article, recipient)().status_code == 201

    # Onuncu yer için ilk dokuzun dışındaki iki ayrı öneri yarışır.
    responses = _interleave(
        moment, "INSERT INTO ", _recommendation(committed, *pairs[9]), _recommendation(committed, 5, recipient)
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == {"errors": {"recommendation": ["daily limit reached"]}}
    assert _recommended_count(committed["first"]) + _recommended_count(committed["second"]) == 10


def _unfollow(committed):
    path = f"/api/profiles/{committed['names']['sender']}/follow"
    return lambda: _call("DELETE", path, headers=committed["first"])


def _block(committed, blocker):
    other = "first" if blocker == "sender" else "sender"
    path = f"/api/profiles/{committed['names'][other]}/block"
    return lambda: _call("POST", path, headers=committed[blocker])


def _removal(committed, action):
    if action == "unfollow":
        return _unfollow(committed), 200
    if action == "delete-recipient":
        return lambda: _delete_account(committed["first"]), 204
    return _block(committed, "sender" if action == "sender-blocks" else "first"), 200


REMOVALS = pytest.mark.parametrize("action", ["unfollow", "sender-blocks", "recipient-blocks", "delete-recipient"])


@MOMENTS
@REMOVALS
def test_removal_while_recommending_gives_no_server_error(committed, record_property, moment, action):
    record_property("wi", f"{CHANGE}#1.4")
    remove, removed_status = _removal(committed, action)

    sent, removed = _interleave(moment, "INSERT INTO ", _recommendation(committed, 0), remove)

    _assert_accepted_or_not_follower(sent)
    assert removed.status_code == removed_status, removed.text


@MOMENTS
@REMOVALS
def test_recommending_while_removal_is_in_progress_gives_no_server_error(committed, record_property, moment, action):
    record_property("wi", f"{CHANGE}#1.4")
    remove, removed_status = _removal(committed, action)

    removed, sent = _interleave(moment, "DELETE FROM FOLLOWS", remove, _recommendation(committed, 0))

    assert removed.status_code == removed_status, removed.text
    _assert_accepted_or_not_follower(sent)


@MOMENTS
def test_sender_deleted_while_recommending_leaves_no_notification(committed, record_property, moment):
    record_property("wi", f"{CHANGE}#1.4")

    sent, deleted = _interleave(
        moment, "INSERT INTO ", _recommendation(committed, 0), lambda: _delete_account(committed["sender"])
    )

    _assert_accepted_or_refused_by_sender_deletion(sent)
    assert deleted.status_code == 204, deleted.text
    assert _recommended_count(committed["first"]) == 0


@MOMENTS
def test_recommending_while_sender_is_being_deleted_gives_no_server_error(committed, record_property, moment):
    record_property("wi", f"{CHANGE}#1.4")

    deleted, sent = _interleave(
        moment, "DELETE FROM FOLLOWS", lambda: _delete_account(committed["sender"]), _recommendation(committed, 0)
    )

    assert deleted.status_code == 204, deleted.text
    _assert_accepted_or_refused_by_sender_deletion(sent)
    assert _recommended_count(committed["first"]) == 0
