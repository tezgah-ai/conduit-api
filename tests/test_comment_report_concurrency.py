"""Aynı anda gelen şikâyet istekleri ve şikâyet yazılırken silinen yorum ya da hesap."""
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
    """Gerçekten commit edilen veri: `writer`ın makalesinde `ali`nin yorumu ve `veli`. Sonda hesaplar silinir."""
    data = {"headers": {}}
    try:
        for key in ("writer", "ali", "veli"):
            username = f"{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            data["headers"][key] = {"Authorization": f"Token {response.json()['user']['token']}"}
        article = {"title": f"report {secrets.token_hex(6)}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["headers"]["writer"], json={"article": article})
        assert response.status_code == 201
        slug = response.json()["article"]["slug"]
        data["comments"] = f"/api/articles/{slug}/comments"
        data["reports"] = f"/api/articles/{slug}/comment-reports"
        response = _call(
            "POST", data["comments"], headers=data["headers"]["ali"], json={"comment": {"body": "yorum"}}
        )
        assert response.status_code == 201
        data["comment"] = response.json()["comment"]["id"]
        yield data
    finally:
        for headers in data["headers"].values():
            _call("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})


@contextmanager
def _paused(moment):
    """Şikâyeti ilk yazan request'i `release` set edilene kadar bekletir."""
    from conduit.models.comment_report import CommentReport

    write = f"INSERT INTO {CommentReport.__tablename__}".upper()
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


def _interleave(moment, first_request, second_request):
    """İlk request şikâyeti yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"şikâyet yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _report_request(committed):
    path = f"{committed['comments']}/{committed['comment']}/reports"
    headers = committed["headers"]["veli"]
    return lambda: _call("POST", path, headers=headers, json={"report": {"reason": "insult"}})


def _report_rows(committed):
    from conduit.models.comment_report import CommentReport

    query = select(func.count()).select_from(CommentReport).where(CommentReport.comment_id == committed["comment"])
    with get_engine().connect() as conn:
        return conn.execute(query).scalar_one()


@MOMENTS
def test_concurrent_reports_save_one_and_reject_the_other(committed, record_property, moment):
    record_property("wi", "add-comment-reports#1.2")

    responses = _interleave(moment, _report_request(committed), _report_request(committed))

    created, rejected = sorted(responses, key=lambda response: response.status_code)
    assert (created.status_code, rejected.status_code) == (201, 422), rejected.text
    assert rejected.json() == {"errors": {"report": ["already exists"]}}
    assert _report_rows(committed) == 1
    listed = _call("GET", committed["reports"], headers=committed["headers"]["writer"])
    assert listed.json() == {"reports": [{"commentId": committed["comment"], "reasons": {"insult": 1}}]}


@MOMENTS
def test_comment_deleted_while_report_is_written_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-comment-reports#1.2")
    path = f"{committed['comments']}/{committed['comment']}"

    written, deleted = _interleave(
        moment,
        _report_request(committed),
        lambda: _call("DELETE", path, headers=committed["headers"]["ali"]),
    )

    assert deleted.status_code == 204
    assert written.status_code in (201, 404), written.text
    if written.status_code == 404:
        assert written.json() == {"errors": {"comment": ["not found"]}}
    assert _report_rows(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("veli", 401), ("ali", 404), ("writer", 404)])
def test_account_deleted_while_report_is_written_gives_no_server_error(committed, record_property, moment, who, gone):
    record_property("wi", "add-comment-reports#1.2")

    written, deleted = _interleave(
        moment,
        _report_request(committed),
        lambda: _call("DELETE", "/api/user", headers=committed["headers"][who], json={"user": {"password": PASSWORD}}),
    )

    assert deleted.status_code == 204, deleted.text
    assert written.status_code in (201, gone), written.text
    assert _report_rows(committed) == 0
