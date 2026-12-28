"""İstatistik listesi okunurken bir yazı ya da hesap silinir."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from conduit.core.database import get_engine
from conduit.main import app

PATH = "/api/user/article-stats"
PASSWORD = "jakejake"
MAX_STATEMENTS = 60


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _register(username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(headers, title):
    article = {"title": title, "description": "d", "body": "b"}
    response = _call("POST", "/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _committed():
    """Gerçekten commit edilen veri: yazarın iki yazısı; her biri okunmuş, favorilenmiş ve yorumlanmıştır."""
    suffix = secrets.token_hex(6)
    accounts = []
    try:
        for role in ("w", "r"):
            accounts.append(_register(f"stats-{role}-{suffix}"))
        writer, reader = accounts
        slugs = [_create(writer, f"{title} {suffix}") for title in ("Kalan", "Silinen")]
        for slug in slugs:
            assert _call("POST", f"/api/articles/{slug}/reads", headers=reader).status_code == 204
            assert _call("POST", f"/api/articles/{slug}/favorite", headers=reader).status_code == 200
            comment = {"comment": {"body": "yorum"}}
            response = _call("POST", f"/api/articles/{slug}/comments", headers=reader, json=comment)
            assert response.status_code == 201
        yield {"writer": writer, "reader": reader, "kept": slugs[0], "deleted": slugs[1]}
    finally:
        # Testte silinmiş hesap için istek 401 döner; bir şey değişmez.
        for headers in accounts:
            _delete_account(headers)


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


def _list_while(index, headers, delete_request):
    """Liste isteği `index`. ifadede beklerken silme request'ini çalıştırır.

    İstek o kadar ifade çalıştırmadan bittiyse silme yapılmaz ve ikinci değer `None` olur.
    Silme isteğin kilidini bekleyebilir; bu yüzden istek en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused_before(index) as (reached, release):
            listing = pool.submit(_call, "GET", PATH, headers=headers)
            while not reached.is_set() and not listing.done():
                reached.wait(0.05)
            if not reached.is_set():
                return listing.result(), None
            deletion = pool.submit(delete_request)
            wait([deletion], timeout=1)
            release.set()
            return listing.result(timeout=30), deletion.result(timeout=30)


def _delete_article(data):
    return _call("DELETE", f"/api/articles/{data['deleted']}", headers=data["writer"])


def _delete_author(data):
    return _delete_account(data["writer"])


def _delete_reader(data):
    return _delete_account(data["reader"])


@pytest.mark.parametrize(
    ("delete_request", "allowed"),
    [(_delete_article, {200}), (_delete_author, {200, 401}), (_delete_reader, {200})],
    ids=["article", "author", "reader"],
)
def test_delete_during_listing_gives_no_server_error(record_property, delete_request, allowed):
    record_property("wi", "add-article-stats#1.4")
    # Silme, isteğin her SQL ifadesinden önce, her seferinde yeni veriyle denenir.
    for index in range(MAX_STATEMENTS):
        with _committed() as data:
            response, deletion = _list_while(index, data["writer"], lambda: delete_request(data))
        if deletion is None:
            assert response.status_code == 200
            assert response.json()["articlesCount"] == 2
            assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
            return
        assert deletion.status_code == 204
        assert response.status_code in allowed, f"silme {index}. ifadeden önce yapıldı"
        if response.status_code == 200:
            slugs = {article["slug"] for article in response.json()["articles"]}
            if delete_request is _delete_article:
                assert data["kept"] in slugs
            if delete_request is _delete_reader:
                assert slugs == {data["kept"], data["deleted"]}
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")
