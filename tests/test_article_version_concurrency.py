"""Aynı anda gelen güncelleme, geri dönme ve silme istekleri.

İlk request her SQL ifadesinden sonra bekletilir (her seferinde yeni veriyle) ve o sırada ikincisi çalıştırılır.
"""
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
MAX_STATEMENTS = 80


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _create(headers, title):
    article = {"title": title, "description": "d", "body": "b0"}
    response = _call("POST", "/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


@contextmanager
def _committed():
    """Gerçekten commit edilen veri: yazar ve iki makalesi."""
    from conduit.models.article import Article
    from conduit.models.user import User

    suffix = secrets.token_hex(6)
    username = f"version-{suffix}"
    try:
        user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
        response = _call("POST", "/api/users", json={"user": user})
        assert response.status_code == 201
        headers = {"Authorization": f"Token {response.json()['user']['token']}"}
        yield {
            "headers": headers,
            "suffix": suffix,
            "slug": _create(headers, f"version {suffix}"),
            "other": _create(headers, f"other {suffix}"),
        }
    finally:
        with get_engine().begin() as conn:
            ids = list(conn.scalars(select(User.id).where(User.username == username)))
            conn.execute(delete(Article).where(Article.author_id.in_(ids)))
            conn.execute(delete(User).where(User.id.in_(ids)))


def _put(data, slug, **fields):
    return _call("PUT", f"/api/articles/{slug}", headers=data["headers"], json={"article": fields})


def _version_list(data, slug):
    response = _call("GET", f"/api/articles/{slug}/versions", headers=data["headers"])
    assert response.status_code == 200
    return response.json()["versions"]


def _version_bodies(data, slug):
    """Sürümlerin gövdeleri, en yeni önce."""
    bodies = []
    for item in _version_list(data, slug):
        response = _call("GET", f"/api/articles/{slug}/versions/{item['id']}", headers=data["headers"])
        assert response.status_code == 200
        bodies.append(response.json()["version"]["body"])
    return bodies


def _body(slug):
    response = _call("GET", f"/api/articles/{slug}")
    assert response.status_code == 200
    return response.json()["article"]["body"]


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


def test_concurrent_updates_keep_the_intermediate_version(record_property):
    record_property("wi", "add-article-versions#1.2")
    for index in range(MAX_STATEMENTS):
        with _committed() as data:
            slug = data["slug"]
            one, two = _during(
                index, lambda: _put(data, slug, body="b1"), lambda: _put(data, slug, body="b2")
            )
            if two is None:
                assert one.status_code == 200
                assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
                return
            assert (one.status_code, two.status_code) == (200, 200), f"{index}. ifadeden sonra"
            final = _body(slug)
            assert final in ("b1", "b2")
            intermediate = "b2" if final == "b1" else "b1"
            assert _version_bodies(data, slug) == [intermediate, "b0"], f"{index}. ifadeden sonra"
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")


def test_updates_competing_for_a_slug_save_one_version_each(record_property):
    record_property("wi", "add-article-versions#1.2")
    for index in range(MAX_STATEMENTS):
        with _committed() as data:
            title = f"ortak {data['suffix']}"
            one, two = _during(
                index,
                lambda: _put(data, data["slug"], title=title),
                lambda: _put(data, data["other"], title=title),
            )
            if two is None:
                assert one.status_code == 200
                assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
                return
            assert (one.status_code, two.status_code) == (200, 200), f"{index}. ifadeden sonra"
            for slug in (data["slug"], data["other"]):
                assert len(_version_list(data, slug)) == 1, f"{index}. ifadeden sonra"
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")


@pytest.mark.parametrize("order", ["restore-first", "delete-first"])
def test_version_restore_during_delete_gives_404_or_succeeds(record_property, order):
    record_property("wi", "add-article-versions#1.4")
    restore_first = order == "restore-first"
    for index in range(MAX_STATEMENTS):
        with _committed() as data:
            slug, headers = data["slug"], data["headers"]
            assert _put(data, slug, body="b1").status_code == 200
            [version] = _version_list(data, slug)
            restore_path = f"/api/articles/{slug}/versions/{version['id']}/restore"

            def restore():
                return _call("POST", restore_path, headers=headers)

            def remove():
                return _call("DELETE", f"/api/articles/{slug}", headers=headers)

            first, second = (restore, remove) if restore_first else (remove, restore)
            one, two = _during(index, first, second)
            if two is None:
                assert one.status_code == (200 if restore_first else 204)
                assert index > 0, "istek hiç SQL ifadesi çalıştırmadı"
                return
            restored, removed = (one, two) if restore_first else (two, one)
            assert removed.status_code == 204, f"{index}. ifadeden sonra"
            assert restored.status_code in (200, 404), f"{index}. ifadeden sonra"

            # Silinen yazı geri getirilince: başarılı dönüş kaybolmaz, reddedilen dönüş iz bırakmaz.
            undo = _call("POST", f"/api/user/deleted-articles/{slug}/restore", headers=headers)
            assert undo.status_code == 200
            expected = ("b0", ["b1", "b0"]) if restored.status_code == 200 else ("b1", ["b0"])
            assert (_body(slug), _version_bodies(data, slug)) == expected, f"{index}. ifadeden sonra"
    pytest.fail(f"istek {MAX_STATEMENTS} ifadeden fazlasını çalıştırdı")
