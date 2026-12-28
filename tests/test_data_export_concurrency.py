"""Dışa aktarma sürerken silinen makale ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, or_, select, update

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
# Sorgu sayısı kayıt sayısıyla artmadığı için bir dışa aktarma bundan çok az ifade çalıştırır.
MAX_STATEMENTS = 80


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _register(username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _post(path, headers, expected=200, **kwargs):
    response = _call("POST", path, headers=headers, **kwargs)
    assert response.status_code == expected
    return response


def _article(headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = _post("/api/articles", headers, 201, json={"article": article})
    return response.json()["article"]["slug"]


def _populate(usernames):
    """İki kullanıcının birbirine bağlı kayıtlarını commit eder; `me` dışa aktaran kullanıcıdır."""
    me_name, other_name = usernames
    me, other = _register(me_name), _register(other_name)
    mine = _article(me, f"{me_name} article")
    theirs = _article(other, f"{other_name} article")
    _post(f"/api/articles/{theirs}/favorite", me)
    _post(f"/api/articles/{theirs}/reads", me, 204)
    _post(f"/api/articles/{theirs}/read-later", me)
    _post(f"/api/articles/{theirs}/comments", me, 201, json={"comment": {"body": "x"}})
    _post(f"/api/articles/{theirs}/comments", other, 201, json={"comment": {"body": f"@{me_name}"}})
    _post(f"/api/articles/{mine}/pin", me)
    _post(f"/api/articles/{mine}/comments", other, 201, json={"comment": {"body": "y"}})
    _post(f"/api/articles/{mine}/favorite", other)
    _post(f"/api/profiles/{other_name}/follow", me)
    _post(f"/api/profiles/{me_name}/follow", other)
    return {"me": me, "other": other, "mine": mine, "theirs": theirs}


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.favorite import Favorite
    from conduit.models.follow import Follow
    from conduit.models.notification import Notification
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Notification).where(or_(Notification.recipient_id.in_(ids), Notification.actor_id.in_(ids))))
        conn.execute(delete(Favorite).where(Favorite.user_id.in_(ids)))
        conn.execute(delete(Follow).where(or_(Follow.follower_id.in_(ids), Follow.followed_id.in_(ids))))
        conn.execute(delete(Comment).where(Comment.author_id.in_(ids)))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@contextmanager
def _committed():
    suffix = secrets.token_hex(6)
    usernames = (f"me-{suffix}", f"other-{suffix}")
    try:
        yield _populate(usernames)
    finally:
        _remove_committed(usernames)


@contextmanager
def _paused_before(index):
    """`index` sıra numaralı (0'dan) SQL ifadesinden önce, onu çalıştıran request'i bekletir."""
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
    event.listen(engine, "before_cursor_execute", pause)
    try:
        yield reached, release
    finally:
        release.set()
        event.remove(engine, "before_cursor_execute", pause)


def _export_while(index, headers, delete_request):
    """Dışa aktarma `index`. ifadede beklerken silme request'ini çalıştırır.

    Dışa aktarma o kadar ifade çalıştırmadan bittiyse silme yapılmaz ve ikinci değer `None` olur.
    Silme, dışa aktarmanın kilidini bekleyebilir; bu yüzden dışa aktarma en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused_before(index) as (reached, release):
            export = pool.submit(_call, "GET", "/api/user/export", headers=headers)
            while not reached.is_set() and not export.done():
                reached.wait(0.05)
            if not reached.is_set():
                return export.result(), None
            deletion = pool.submit(delete_request)
            wait([deletion], timeout=1)
            release.set()
            return export.result(timeout=30), deletion.result(timeout=30)


def _delete_during_every_statement(delete_request, check_export, prepare=lambda data: None):
    """Silmeyi dışa aktarmanın her SQL ifadesinden önce, her seferinde yeni veriyle dener.

    `prepare`, yarışan dışa aktarmadan önce veriyle çalışır.
    """
    for index in range(MAX_STATEMENTS):
        with _committed() as data:
            prepare(data)
            export, deletion = _export_while(index, data["me"], lambda: delete_request(data))
        if deletion is None:
            assert export.status_code == 200
            assert index > 0, "dışa aktarma hiç SQL ifadesi çalıştırmadı"
            return
        assert deletion.status_code == 204
        check_export(export, index)
    pytest.fail(f"dışa aktarma {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")


@pytest.mark.parametrize(("owner", "article"), [("other", "theirs"), ("me", "mine")], ids=["other", "own"])
def test_article_deleted_during_export_gives_no_server_error(record_property, owner, article):
    record_property("wi", "add-data-export#1.4")

    def delete_article(data):
        return _call("DELETE", f"/api/articles/{data[article]}", headers=data[owner])

    def check(export, index):
        assert export.status_code == 200, f"silme {index}. ifadeden önce yapıldı"

    _delete_during_every_statement(delete_article, check)


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


def test_other_account_deleted_during_export_gives_no_server_error(record_property):
    record_property("wi", "add-data-export#1.5")

    def check(export, index):
        assert export.status_code == 200, f"silme {index}. ifadeden önce yapıldı"

    _delete_during_every_statement(lambda data: _delete_account(data["other"]), check)


def _content(export):
    """Dışa aktarmalar arasında karşılaştırılan veri.

    Zamanı gelen makale yayımlanınca taslak ve zaman alanları değişir, sırası da değişebilir.
    """
    content = {key: value for key, value in export.items() if key != "exportedAt"}
    content["articles"] = sorted((a["slug"], a["title"], a["body"]) for a in export["articles"])
    return content


def _schedule_due_article(headers):
    """Yayın zamanı gelmiş ama henüz yayımlanmamış bir makale bırakır."""
    from conduit.models.article import Article

    article = {"title": f"due {secrets.token_hex(6)}", "description": "d", "body": "b"}
    article["publishAt"] = "2099-01-01T10:00:00Z"
    slug = _post("/api/articles", headers, 201, json={"article": article}).json()["article"]["slug"]
    return slug, update(Article).where(Article.slug == slug).values(publish_at=datetime.now(UTC))


@pytest.mark.parametrize("due", [False, True], ids=["plain", "due-article"])
def test_own_account_deleted_during_export_gives_complete_data_or_401(record_property, due):
    record_property("wi", "fix-concurrent-deletion-errors#1.4")
    expected = {}

    def prepare(data):
        if due:
            _, make_due = _schedule_due_article(data["me"])
        # Silme olmadan alınan dışa aktarma eksiksiz verinin ölçüsüdür.
        response = _call("GET", "/api/user/export", headers=data["me"])
        assert response.status_code == 200
        expected.clear()
        expected.update(_content(response.json()))
        if due:
            # Ölçü alındıktan sonra zamanı gelir: yayımlama yarışan dışa aktarmada yapılır.
            with get_engine().begin() as conn:
                conn.execute(make_due)

    def check(export, index):
        moment = f"silme {index}. ifadeden önce yapıldı"
        assert export.status_code in (200, 401), moment
        if export.status_code == 401:
            assert export.json() == TOKEN_INVALID, moment
        else:
            assert _content(export.json()) == expected, moment

    _delete_during_every_statement(lambda data: _delete_account(data["me"]), check, prepare)


def test_export_checks_the_account_still_exists_after_reading(record_property):
    record_property("wi", "fix-concurrent-deletion-errors#1.3")

    for index in range(MAX_STATEMENTS):
        username = f"me-{secrets.token_hex(6)}"
        try:
            me = _register(username)
            slug = _article(me, f"{username} article")
            _post(f"/api/articles/{slug}/comments", me, 201, json={"comment": {"body": "yorum"}})

            export, deletion = _export_while(index, me, lambda: _delete_account(me))
        finally:
            _remove_committed((username,))

        if deletion is None:
            assert export.status_code == 200
            assert index > 0, "dışa aktarma hiç SQL ifadesi çalıştırmadı"
            return
        moment = f"silme {index}. ifadeden önce yapıldı"
        assert deletion.status_code == 204, moment
        assert export.status_code in (200, 401), moment
        if export.status_code == 401:
            assert export.json() == TOKEN_INVALID, moment
        else:
            assert [article["slug"] for article in export.json()["articles"]] == [slug], moment
            assert [comment["body"] for comment in export.json()["comments"]] == ["yorum"], moment
    pytest.fail(f"dışa aktarma {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")
