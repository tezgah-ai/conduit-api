"""Aynı anda gelen soru ve cevap istekleri; soru ya da cevap yazılırken silinen soru ya da hesap."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, or_, select

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)
ACCOUNT_DELETE = "DELETE FROM USERS"


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


@pytest.fixture
def committed():
    """Gerçekten commit edilen iki kullanıcı: `ali` (yazar) ve `veli` (soran). Sonda hesapları silinir."""
    from conduit.models.user import User

    data = {}
    try:
        for key in ("ali", "veli"):
            username = f"q-{key}-{secrets.token_hex(6)}"
            user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
            response = _call("POST", "/api/users", json={"user": user})
            assert response.status_code == 201
            headers = {"Authorization": f"Token {response.json()['user']['token']}"}
            with get_engine().connect() as conn:
                user_id = conn.execute(select(User.id).where(User.username == username)).scalar_one()
            data[key] = {"username": username, "headers": headers, "id": user_id}
        yield data
    finally:
        for user in data.values():
            _call("DELETE", "/api/user", headers=user["headers"], json={"user": {"password": PASSWORD}})


def _write(verb):
    """Soru tablosuna yazan ifadenin başı, örnek: `INSERT INTO QUESTIONS`."""
    from conduit.models.question import Question

    return f"{verb} {Question.__tablename__}".upper()


@contextmanager
def _paused(moment, write):
    """`write` içeren ifadeyi ilk çalıştıran request'i `release` set edilene kadar bekletir."""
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
    """İlk request `write` ifadesindeyken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, write) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"beklenen kayıt yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _ask_request(committed, body="soru"):
    payload = {"question": {"author": committed["ali"]["username"], "body": body}}
    return lambda: _call("POST", "/api/questions", headers=committed["veli"]["headers"], json=payload)


def _answer_request(committed, question_id, answer="cevap"):
    payload = {"question": {"answer": answer}}
    path = f"/api/questions/{question_id}"
    return lambda: _call("PUT", path, headers=committed["ali"]["headers"], json=payload)


def _delete_question_request(committed, question_id):
    path = f"/api/questions/{question_id}"
    return lambda: _call("DELETE", path, headers=committed["ali"]["headers"])


def _delete_account_request(committed, who):
    body = {"user": {"password": PASSWORD}}
    return lambda: _call("DELETE", "/api/user", headers=committed[who]["headers"], json=body)


def _seed(committed):
    response = _ask_request(committed)()
    assert response.status_code == 201
    return response.json()["question"]["id"]


def _questions(committed):
    from conduit.models.question import Question

    ids = [committed["ali"]["id"], committed["veli"]["id"]]
    with get_engine().connect() as conn:
        query = select(func.count()).select_from(Question)
        return conn.execute(query.where(or_(Question.asker_id.in_(ids), Question.author_id.in_(ids)))).scalar_one()


def _notifications(committed, who):
    from conduit.models.notification import Notification

    with get_engine().connect() as conn:
        query = select(func.count()).select_from(Notification)
        return conn.execute(query.where(Notification.recipient_id == committed[who]["id"])).scalar_one()


@MOMENTS
def test_concurrent_questions_save_only_one(committed, record_property, moment):
    record_property("wi", "add-author-questions#1.5")

    responses = _interleave(
        moment, _write("INSERT INTO"), _ask_request(committed, "birinci"), _ask_request(committed, "ikinci")
    )

    assert sorted(response.status_code for response in responses) == [201, 422]
    refused = next(response for response in responses if response.status_code == 422)
    assert refused.json() == {"errors": {"question": ["already pending"]}}
    assert _questions(committed) == 1
    assert _notifications(committed, "ali") == 1


@MOMENTS
def test_concurrent_answers_write_only_one(committed, record_property, moment):
    record_property("wi", "add-author-questions#1.5")
    question_id = _seed(committed)

    first, second = _interleave(
        moment,
        _write("UPDATE"),
        _answer_request(committed, question_id, "birinci"),
        _answer_request(committed, question_id, "ikinci"),
    )

    assert sorted([first.status_code, second.status_code]) == [200, 422]
    refused = first if first.status_code == 422 else second
    assert refused.json() == {"errors": {"question": ["already answered"]}}
    listed = _call("GET", "/api/questions", params={"author": committed["ali"]["username"]}).json()
    assert [item["answer"] for item in listed["questions"]] == ["birinci" if first.status_code == 200 else "ikinci"]
    assert _notifications(committed, "veli") == 1


@MOMENTS
def test_question_deleted_while_being_answered_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-author-questions#1.5")
    question_id = _seed(committed)

    answered, deleted = _interleave(
        moment,
        _write("UPDATE"),
        _answer_request(committed, question_id),
        _delete_question_request(committed, question_id),
    )

    assert deleted.status_code == 204
    assert answered.status_code in (200, 404)
    assert _questions(committed) == 0
    assert _notifications(committed, "veli") == 0


@MOMENTS
def test_answer_to_a_question_being_deleted_is_not_found(committed, record_property, moment):
    record_property("wi", "add-author-questions#1.5")
    question_id = _seed(committed)

    deleted, answered = _interleave(
        moment,
        _write("DELETE FROM"),
        _delete_question_request(committed, question_id),
        _answer_request(committed, question_id),
    )

    assert deleted.status_code == 204
    # Silme henüz yapılmamışsa cevap ondan önce yazılabilir; yapıldıysa soru artık cevaplanamaz.
    assert answered.status_code in ((200, 404) if moment == "before_cursor_execute" else (404,))
    if answered.status_code == 404:
        assert answered.json() == {"errors": {"question": ["not found"]}}
    assert _questions(committed) == 0
    assert _notifications(committed, "veli") == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("veli", 401), ("ali", 404)], ids=["asker", "author"])
def test_account_deleted_while_question_is_written_gives_no_server_error(
    committed, record_property, moment, who, gone
):
    record_property("wi", "add-author-questions#1.5")

    written, deleted = _interleave(
        moment, _write("INSERT INTO"), _ask_request(committed), _delete_account_request(committed, who)
    )

    assert deleted.status_code == 204
    assert written.status_code in (201, gone)
    assert _questions(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("veli", 401), ("ali", 404)], ids=["asker", "author"])
def test_question_arriving_during_account_deletion_gives_no_server_error(
    committed, record_property, moment, who, gone
):
    record_property("wi", "add-author-questions#1.5")

    deleted, written = _interleave(
        moment, ACCOUNT_DELETE, _delete_account_request(committed, who), _ask_request(committed)
    )

    assert deleted.status_code == 204
    assert written.status_code in (201, gone)
    assert _questions(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("veli", 404), ("ali", 401)], ids=["asker", "author"])
def test_account_deleted_while_answer_is_written_gives_no_server_error(
    committed, record_property, moment, who, gone
):
    record_property("wi", "add-author-questions#1.5")
    question_id = _seed(committed)

    written, deleted = _interleave(
        moment, _write("UPDATE"), _answer_request(committed, question_id), _delete_account_request(committed, who)
    )

    assert deleted.status_code == 204
    assert written.status_code in (200, gone)
    assert _questions(committed) == 0


@MOMENTS
@pytest.mark.parametrize(("who", "gone"), [("veli", 404), ("ali", 401)], ids=["asker", "author"])
def test_answer_arriving_during_account_deletion_gives_no_server_error(
    committed, record_property, moment, who, gone
):
    record_property("wi", "add-author-questions#1.5")
    question_id = _seed(committed)

    deleted, written = _interleave(
        moment, ACCOUNT_DELETE, _delete_account_request(committed, who), _answer_request(committed, question_id)
    )

    assert deleted.status_code == 204
    assert written.status_code in (200, gone)
    assert _questions(committed) == 0
