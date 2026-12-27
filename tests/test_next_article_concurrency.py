"""Sıradaki makale istenirken seçilen makale ya da yazarı silinir."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select

from conduit.core.database import get_engine
from conduit.main import app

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


def _create(headers, title, tag):
    article = {"title": title, "description": "d", "body": "b", "tagList": [tag]}
    response = _call("POST", "/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


@contextmanager
def _committed():
    """Gerçekten commit edilen veri: `chosen`, `current` ile aynı benzersiz etiketli daha eski makaledir."""
    from conduit.models.article import Article
    from conduit.models.user import User

    suffix = secrets.token_hex(6)
    usernames = (f"next-a-{suffix}", f"next-r-{suffix}")
    try:
        writer, author = (_register(username) for username in usernames)
        chosen = _create(writer, f"Secilen {suffix}", suffix)
        current = _create(author, f"Okunan {suffix}", suffix)
        yield {"writer": writer, "chosen": chosen, "current": current}
    finally:
        with get_engine().begin() as conn:
            ids = select(User.id).where(User.username.in_(usernames))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.username.in_(usernames)))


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


def _next_while(index, path, delete_request):
    """`next` isteği `index`. ifadede beklerken silme request'ini çalıştırır.

    İstek o kadar ifade çalıştırmadan bittiyse silme yapılmaz ve ikinci değer `None` olur.
    Silme isteğin kilidini bekleyebilir; bu yüzden istek en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused_before(index) as (reached, release):
            reading = pool.submit(_call, "GET", path)
            while not reached.is_set() and not reading.done():
                reached.wait(0.05)
            if not reached.is_set():
                return reading.result(), None
            deletion = pool.submit(delete_request)
            wait([deletion], timeout=1)
            release.set()
            return reading.result(timeout=30), deletion.result(timeout=30)


def _delete_article(data):
    return _call("DELETE", f"/api/articles/{data['chosen']}", headers=data["writer"])


def _delete_author(data):
    return _call("DELETE", "/api/user", headers=data["writer"], json={"user": {"password": PASSWORD}})


@pytest.mark.parametrize("delete_request", [_delete_article, _delete_author], ids=["article", "author"])
def test_deleting_the_chosen_article_during_request_gives_no_server_error(record_property, delete_request):
    record_property("wi", "add-next-article#1.5")
    # Silme, isteğin her SQL ifadesinden önce, her seferinde yeni veriyle denenir.
    for index in range(MAX_STATEMENTS):
        with _committed() as data:
            path = f"/api/articles/{data['current']}/next"
            response, deletion = _next_while(index, path, lambda: delete_request(data))
        if deletion is None:
            assert response.status_code == 200
            assert response.json()["article"]["slug"] == data["chosen"]
            assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
            return
        assert deletion.status_code == 204
        assert response.status_code == 200, f"silme {index}. ifadeden önce yapıldı"
        assert "article" in response.json()
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")
