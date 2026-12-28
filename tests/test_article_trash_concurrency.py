"""Silme, geri getirme ve kalıcı silme ile aynı anda gelen istekler sunucu hatası döndürmez.

İlk request her SQL ifadesinden sonra bekletilir (her seferinde yeni veriyle) ve o sırada ikincisi çalıştırılır.
"""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, or_, select

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
MAX_STATEMENTS = 80


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _register(username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


@contextmanager
def _committed(trashed):
    """Gerçekten commit edilen veri: yazar, okuyucu ve bir makale; `trashed` ise makale silinmiştir."""
    suffix = secrets.token_hex(6)
    usernames = (f"trash-w-{suffix}", f"trash-r-{suffix}")
    try:
        data = {"writer": _register(usernames[0]), "reader": _register(usernames[1])}
        article = {"title": f"trash {suffix}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        if trashed:
            assert _delete_article(data).status_code == 204
        yield data
    finally:
        _remove_committed(usernames)


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.favorite import Favorite
    from conduit.models.notification import Notification
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Notification).where(or_(Notification.recipient_id.in_(ids), Notification.actor_id.in_(ids))))
        conn.execute(delete(Favorite).where(Favorite.user_id.in_(ids)))
        conn.execute(delete(Comment).where(Comment.author_id.in_(ids)))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


def _delete_article(data):
    return _call("DELETE", f"/api/articles/{data['slug']}", headers=data["writer"])


def _restore(data):
    return _call("POST", f"/api/user/deleted-articles/{data['slug']}/restore", headers=data["writer"])


def _purge(data):
    return _call("DELETE", f"/api/user/deleted-articles/{data['slug']}", headers=data["writer"])


def _favorite(data):
    return _call("POST", f"/api/articles/{data['slug']}/favorite", headers=data["reader"])


def _comment(data):
    path = f"/api/articles/{data['slug']}/comments"
    return _call("POST", path, headers=data["reader"], json={"comment": {"body": "x"}})


def _delete_account(data):
    return _call("DELETE", "/api/user", headers=data["writer"], json={"user": {"password": PASSWORD}})


@contextmanager
def _paused_after(index):
    """`index` sıra numaralı (0'dan) SQL ifadesinden sonra, onu çalıştıran request'i bekletir."""
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()
    seen = []

    def pause(conn, cursor, statement, parameters, context, executemany):
        with lock:
            if reached.is_set():
                return
            seen.append(statement)
            if len(seen) <= index:
                return
            reached.set()
        release.wait(15)

    engine = get_engine()
    event.listen(engine, "after_cursor_execute", pause)
    try:
        yield reached, release
    finally:
        release.set()
        event.remove(engine, "after_cursor_execute", pause)


def _during(index, first_request, second_request):
    """İlk request `index`. ifadede beklerken ikincisini çalıştırır.

    İlk request o kadar ifade çalıştırmadan bittiyse ikincisi çalışmaz ve ikinci değer `None` olur.
    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused_after(index) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            if not reached.is_set():
                return first.result(), None
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _race(trashed, first, second, alone, check):
    """`second`, `first` isteğinin her SQL ifadesinden sonra denenir; `alone`, `first`ün tek başına status'udur."""
    for index in range(MAX_STATEMENTS):
        with _committed(trashed) as data:
            one, two = _during(index, lambda: first(data), lambda: second(data))
            if two is None:
                assert one.status_code == alone
                assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
                return
            assert one.status_code < 500 and two.status_code < 500, f"{index}. ifadeden sonra"
            check(data, one, two)
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")


def _status(data):
    return _call("GET", f"/api/articles/{data['slug']}").status_code


def test_two_restores_give_no_server_error(record_property):
    record_property("wi", "add-article-trash#1.7")

    def check(data, first, second):
        assert sorted([first.status_code, second.status_code]) in ([200, 200], [200, 404])
        assert _status(data) == 200

    _race(True, _restore, _restore, 200, check)


def test_two_purges_give_no_server_error(record_property):
    record_property("wi", "add-article-trash#1.7")

    def check(data, first, second):
        assert sorted([first.status_code, second.status_code]) in ([204, 204], [204, 404])
        assert _restore(data).status_code == 404

    _race(True, _purge, _purge, 204, check)


@pytest.mark.parametrize("order", ["restore-first", "purge-first"])
def test_restore_and_purge_give_no_server_error(record_property, order):
    record_property("wi", "add-article-trash#1.7")
    restore_first = order == "restore-first"

    def check(data, one, two):
        restored, purged = (one, two) if restore_first else (two, one)
        # Yalnızca biri başarılı olur: geri gelen makale silinmiş sayılmaz, silinen geri getirilemez.
        assert (restored.status_code, purged.status_code) in ((200, 404), (404, 204))
        assert _status(data) == (200 if restored.status_code == 200 else 404)

    if restore_first:
        _race(True, _restore, _purge, 200, check)
    else:
        _race(True, _purge, _restore, 204, check)


@pytest.mark.parametrize("order", ["write-first", "delete-first"])
@pytest.mark.parametrize(("write", "created"), [(_favorite, 200), (_comment, 201)], ids=["favorite", "comment"])
def test_delete_and_new_interaction_give_no_server_error(record_property, write, created, order):
    record_property("wi", "add-article-trash#1.7")
    write_first = order == "write-first"

    def check(data, one, two):
        written, deleted = (one, two) if write_first else (two, one)
        assert deleted.status_code == 204
        assert written.status_code in (created, 404)
        assert _status(data) == 404
        restored = _restore(data)
        assert restored.status_code == 200
        # Başarılı dönen ekleme kaybolmaz, reddedilen ekleme kalmaz.
        added = 1 if written.status_code == created else 0
        if write is _favorite:
            assert restored.json()["article"]["favoritesCount"] == added
        else:
            comments = _call("GET", f"/api/articles/{data['slug']}/comments")
            assert len(comments.json()["comments"]) == added

    if write_first:
        _race(False, write, _delete_article, created, check)
    else:
        _race(False, _delete_article, write, 204, check)


@pytest.mark.parametrize("order", ["action-first", "account-first"])
@pytest.mark.parametrize(("action", "done"), [(_restore, 200), (_purge, 204)], ids=["restore", "purge"])
def test_deleting_account_with_deleted_article_gives_no_server_error(record_property, action, done, order):
    record_property("wi", "add-article-trash#1.7")
    from conduit.models.article import Article

    action_first = order == "action-first"

    def check(data, one, two):
        acted, account = (one, two) if action_first else (two, one)
        assert account.status_code == 204
        assert acted.status_code in (done, 401, 404)
        with get_engine().connect() as conn:
            query = select(func.count()).select_from(Article).where(Article.slug == data["slug"])
            assert conn.execute(query).scalar_one() == 0

    if action_first:
        _race(True, action, _delete_account, done, check)
    else:
        _race(True, _delete_account, action, 204, check)
