"""RSS okunurken silinen yazar hesabı."""
import secrets
import threading
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, update

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}
# Sorgu sayısı yazı sayısıyla artmadığı için bir RSS okuması bundan çok az ifade çalıştırır.
MAX_STATEMENTS = 40


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _register(username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(headers, title, tag, **fields):
    article = {"title": title, "description": "d", "body": "b", "tagList": [tag], **fields}
    response = _call("POST", "/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _delete_account(headers):
    return _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _committed(due):
    """Aynı etikette iki yazarın commit edilmiş yazıları; `due` ise zamanı gelmiş ama yayımlanmamış bir yazı da."""
    from conduit.models.article import Article

    suffix = secrets.token_hex(6)
    author, other, tag = f"rss-a-{suffix}", f"rss-b-{suffix}", f"rss-{suffix}"
    headers = []
    try:
        headers.append(_register(author))
        headers.append(_register(other))
        titles = [f"ilk {suffix}", f"ikinci {suffix}"]
        for title in titles:
            _create(headers[0], title, tag)
        other_title = f"öteki {suffix}"
        _create(headers[1], other_title, tag)
        if due:
            titles.append(f"zamanlı {suffix}")
            slug = _create(headers[0], titles[-1], tag, publishAt="2099-01-01T10:00:00Z")
            with get_engine().begin() as conn:
                conn.execute(update(Article).where(Article.slug == slug).values(publish_at=datetime.now(UTC)))
        yield {
            "author": author,
            "tag": tag,
            "headers": headers[0],
            "titles": set(titles),
            "other_title": other_title,
        }
    finally:
        # Hesap silme içeriği de siler; zaten silinmiş hesap 401 döner.
        for owned in headers:
            _delete_account(owned)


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


def _read_while_deleting(index, path, headers):
    """RSS okuması `index`. ifadede beklerken hesabı siler.

    Okuma o kadar ifade çalıştırmadan bittiyse silme yapılmaz ve ikinci değer `None` olur.
    Silme, okumanın kilidini bekleyebilir; bu yüzden okuma en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused_before(index) as (reached, release):
            read = pool.submit(_call, "GET", path)
            while not reached.is_set() and not read.done():
                reached.wait(0.05)
            if not reached.is_set():
                return read.result(), None
            deletion = pool.submit(_delete_account, headers)
            wait([deletion], timeout=1)
            release.set()
            return read.result(timeout=30), deletion.result(timeout=30)


def _titles(response):
    return [item.findtext("title") for item in ET.fromstring(response.content).iter("item")]


@pytest.mark.parametrize("due", [False, True], ids=["plain", "due-article"])
@pytest.mark.parametrize("kind", ["authors", "tags"])
def test_author_account_deleted_during_read_gives_no_server_error(record_property, kind, due):
    record_property("wi", "add-rss-feeds#1.6")

    for index in range(MAX_STATEMENTS):
        with _committed(due) as data:
            name = data["author"] if kind == "authors" else data["tag"]
            response, deletion = _read_while_deleting(index, f"/api/rss/{kind}/{name}", data["headers"])

        if deletion is None:
            assert response.status_code == 200
            assert index > 0, "RSS okuması hiç SQL ifadesi çalıştırmadı"
            return
        moment = f"silme {index}. ifadeden önce yapıldı"
        assert deletion.status_code == 204, moment
        if kind == "authors":
            assert response.status_code in (200, 404), moment
            if response.status_code == 404:
                assert response.json() == PROFILE_NOT_FOUND, moment
            else:
                assert set(_titles(response)) <= data["titles"], moment
        else:
            assert response.status_code == 200, moment
            titles = set(_titles(response))
            assert data["other_title"] in titles, moment
            assert titles <= data["titles"] | {data["other_title"]}, moment
    pytest.fail(f"RSS okuması {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")
