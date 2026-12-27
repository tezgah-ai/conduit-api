"""Şifre yenileme: `POST` ve `PUT /api/users/password-reset`, test posta kutusu ve token'ların ömrü.

Testlerin ürün kodundan beklediği adlar:
- `password_reset_tokens` tablosu ve `user_id`, `token_hash`, `expires_at` kolonları.
- `MAIL_TEST_MAILBOX` ve `WEB_URL` ortam değişkenleri request anında okunur.
"""
import logging
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from conduit.core.database import get_engine
from conduit.main import app

WEB_URL = "https://web.example.test"
RESET = "/api/users/password-reset"
PASSWORD = "jakejake"
NEW_PASSWORD = "newpassword"
BLANK = ["can't be blank"]
INVALID = ["is invalid"]
TOKEN_INVALID = {"errors": {"token": INVALID}}


@pytest.fixture(autouse=True)
def mail_settings(monkeypatch):
    monkeypatch.setenv("MAIL_TEST_MAILBOX", "1")
    monkeypatch.setenv("WEB_URL", WEB_URL)


def _register(client, email=None):
    """Benzersiz bir kullanıcı kaydeder; e-postasını ve `Authorization` header'ını döner."""
    suffix = secrets.token_hex(6)
    email = email or f"reset-{suffix}@jake.jake"
    user = {"username": f"reset-{suffix}", "email": email, "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return email, {"Authorization": f"Token {response.json()['user']['token']}"}


def _request_reset(client, email, **kwargs):
    return client.post(RESET, json={"user": {"email": email}}, **kwargs)


def _mails(client, email):
    response = client.get("/api/test/mails", params={"to": email})
    assert response.status_code == 200
    return response.json()["mails"]


def _link(mail):
    match = re.search(re.escape(WEB_URL) + r"/reset-password\?[^\s\"'<>]+", mail["body"])
    assert match, f"mailde yenileme bağlantısı yok: {mail['body']!r}"
    return match.group(0).rstrip(".,)")


def _token_of(mail):
    values = parse_qs(urlsplit(_link(mail)).query).get("token")
    assert values, "bağlantıda token parametresi yok"
    return values[0]


def _new_token(client, email):
    """Bağlantı ister ve en yeni maildeki token'ı döner."""
    assert _request_reset(client, email).status_code == 204
    return _token_of(_mails(client, email)[0])


def _reset(client, token, password=NEW_PASSWORD):
    return client.put(RESET, json={"user": {"token": token, "password": password}})


def _login_status(client, email, password):
    return client.post("/api/users/login", json={"user": {"email": email, "password": password}}).status_code


def _user_id(session, email):
    user_id = session.execute(text("SELECT id FROM users WHERE email = :email"), {"email": email}).scalar_one()
    session.commit()
    return user_id


def _token_rows(session, user_id):
    query = text("SELECT * FROM password_reset_tokens WHERE user_id = :user_id")
    rows = session.execute(query, {"user_id": user_id}).mappings().all()
    session.commit()
    return rows


def _age_tokens(session, email, age):
    """Kullanıcının token'larını `age` kadar önce verilmiş gibi yapar."""
    user_id = _user_id(session, email)
    result = session.execute(
        text("UPDATE password_reset_tokens SET expires_at = expires_at - :age WHERE user_id = :user_id"),
        {"age": age, "user_id": user_id},
    )
    assert result.rowcount == 1
    session.commit()


# 1.1: token kayıtları


def test_deleting_account_removes_its_reset_tokens(client, session, record_property):
    record_property("wi", "add-password-reset#1.1")
    email, headers = _register(client)
    other, _ = _register(client)
    _new_token(client, email)
    _new_token(client, other)
    user_id, other_id = _user_id(session, email), _user_id(session, other)
    assert len(_token_rows(session, user_id)) == 1

    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _token_rows(session, user_id) == []
    assert len(_token_rows(session, other_id)) == 1


# 1.2: mail gönderimi


def test_reset_mail_is_kept_in_the_test_mailbox(client, record_property):
    record_property("wi", "add-password-reset#1.2")
    email, _ = _register(client)

    assert _request_reset(client, email).status_code == 204

    mails = _mails(client, email)
    assert len(mails) == 1
    assert set(mails[0]) == {"to", "subject", "body"}
    assert mails[0]["to"] == email
    assert isinstance(mails[0]["subject"], str) and mails[0]["subject"]
    _token_of(mails[0])


@pytest.mark.parametrize("flag", [None, "0"], ids=["unset", "zero"])
def test_without_test_mailbox_only_a_warning_without_the_link_is_logged(
    client, monkeypatch, caplog, record_property, flag
):
    record_property("wi", "add-password-reset#1.2")
    email, _ = _register(client)
    if flag is None:
        monkeypatch.delenv("MAIL_TEST_MAILBOX")
    else:
        monkeypatch.setenv("MAIL_TEST_MAILBOX", flag)

    with caplog.at_level(logging.DEBUG):
        response = _request_reset(client, email)

    assert response.status_code == 204
    assert any(record.levelno >= logging.WARNING for record in caplog.records)
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "/reset-password" not in logged
    assert "token=" not in logged
    assert "web.example.test" not in logged
    # Kutu kapalıyken istenen mail sonradan da görünmez.
    monkeypatch.setenv("MAIL_TEST_MAILBOX", "1")
    assert _mails(client, email) == []


# 1.3: `GET /api/test/mails`


def test_mailbox_is_empty_for_an_address_without_mail(client, record_property):
    record_property("wi", "add-password-reset#1.3")
    response = client.get("/api/test/mails", params={"to": f"nobody-{secrets.token_hex(6)}@jake.jake"})

    assert response.status_code == 200
    assert response.json() == {"mails": []}


def test_mailbox_lists_only_that_address_newest_first(client, record_property):
    record_property("wi", "add-password-reset#1.3")
    email, _ = _register(client)
    other, _ = _register(client)
    first = _new_token(client, email)
    _new_token(client, other)
    assert _request_reset(client, email).status_code == 204

    mails = _mails(client, email)

    assert [mail["to"] for mail in mails] == [email, email]
    assert _token_of(mails[1]) == first
    assert _token_of(mails[0]) != first


# 1.4: bağlantı isteme


def test_email_is_matched_ignoring_case_and_surrounding_spaces(client, record_property):
    record_property("wi", "add-password-reset#1.4")
    suffix = secrets.token_hex(6)
    email, _ = _register(client, email=f"Jake.Doe-{suffix}@jake.jake")

    response = _request_reset(client, f"  jake.doe-{suffix}@JAKE.JAKE  ")

    assert response.status_code == 204
    assert response.content == b""
    mails = _mails(client, email)
    assert len(mails) == 1
    _token_of(mails[0])


def test_unknown_email_gets_the_same_answer_and_no_mail(client, record_property):
    record_property("wi", "add-password-reset#1.4")
    email = f"nobody-{secrets.token_hex(6)}@jake.jake"

    response = _request_reset(client, email)

    assert response.status_code == 204
    assert response.content == b""
    assert _mails(client, email) == []


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({"user": {}}, {"email": BLANK}),
        ({}, {"email": BLANK}),
        ({"user": {"email": ""}}, {"email": BLANK}),
        ({"user": {"email": "not-an-email"}}, {"email": INVALID}),
        ({"user": {"email": 5}}, {"email": INVALID}),
    ],
    ids=["empty-user", "no-user", "blank", "bad-email", "non-string"],
)
def test_reset_request_validation_errors(client, record_property, body, errors):
    record_property("wi", "add-password-reset#1.4")
    response = client.post(RESET, json=body)

    assert response.status_code == 422
    assert response.json() == {"errors": errors}


def test_tokens_are_random_and_only_their_hash_is_stored(client, session, record_property):
    record_property("wi", "add-password-reset#1.4")
    email, _ = _register(client)
    first = _new_token(client, email)
    second = _new_token(client, email)

    rows = _token_rows(session, _user_id(session, email))

    assert first != second
    assert min(len(first), len(second)) >= 32
    # Önceki token silinir: hesabın tek kaydı kalır.
    assert len(rows) == 1
    assert rows[0]["token_hash"]
    assert all(second not in str(value) for value in rows[0].values())


def test_new_link_invalidates_only_the_same_accounts_old_link(client, record_property):
    record_property("wi", "add-password-reset#1.4")
    email, _ = _register(client)
    other, _ = _register(client)
    other_token = _new_token(client, other)
    old = _new_token(client, email)
    new = _new_token(client, email)

    rejected = _reset(client, old)

    assert rejected.status_code == 422
    assert rejected.json() == TOKEN_INVALID
    assert _reset(client, new).status_code == 204
    assert _reset(client, other_token).status_code == 204


def test_link_is_built_from_web_url_not_from_request_headers(client, record_property):
    record_property("wi", "add-password-reset#1.4")
    email, _ = _register(client)
    headers = {
        "Host": "evil.example",
        "Origin": "https://evil.example",
        "Referer": "https://evil.example/login",
        "X-Forwarded-Host": "evil.example",
    }

    assert _request_reset(client, email, headers=headers).status_code == 204

    mail = _mails(client, email)[0]
    assert _link(mail).startswith(f"{WEB_URL}/reset-password?")
    assert "evil.example" not in mail["body"]


# 1.5: yeni şifre belirleme


def test_reset_changes_the_password(client, record_property):
    record_property("wi", "add-password-reset#1.5")
    email, _ = _register(client)
    token = _new_token(client, email)

    response = _reset(client, token)

    assert response.status_code == 204
    assert response.content == b""
    assert _login_status(client, email, NEW_PASSWORD) == 200
    assert _login_status(client, email, PASSWORD) == 401


@pytest.mark.parametrize(
    ("body", "errors"),
    [
        ({"user": {}}, {"token": BLANK, "password": BLANK}),
        ({}, {"token": BLANK, "password": BLANK}),
        ({"user": {"token": "", "password": ""}}, {"token": BLANK, "password": BLANK}),
        ({"user": {"password": NEW_PASSWORD}}, {"token": BLANK}),
        ({"user": {"token": "not-a-real-token"}}, {"password": BLANK}),
        ({"user": {"token": "not-a-real-token", "password": ""}}, {"password": BLANK}),
        ({"user": {"token": "not-a-real-token", "password": NEW_PASSWORD}}, {"token": INVALID}),
    ],
    ids=["empty-user", "no-user", "blank", "no-token", "no-password", "blank-password", "unknown-token"],
)
def test_reset_validates_fields_before_the_token(client, record_property, body, errors):
    record_property("wi", "add-password-reset#1.5")
    response = client.put(RESET, json=body)

    assert response.status_code == 422
    assert response.json() == {"errors": errors}


def test_rejected_reset_keeps_password_and_token(client, record_property):
    record_property("wi", "add-password-reset#1.5")
    email, _ = _register(client)
    token = _new_token(client, email)

    rejected = _reset(client, token, password="")

    assert rejected.status_code == 422
    assert rejected.json() == {"errors": {"password": BLANK}}
    assert _login_status(client, email, PASSWORD) == 200
    assert _reset(client, token).status_code == 204


@pytest.fixture
def committed():
    """Gerçekten commit edilen bir kullanıcı ve token'ı: `(client, e-posta, token)`. Sonda silinir."""
    client = TestClient(app, raise_server_exceptions=False)
    email, _ = _register(client)
    try:
        yield client, email, _new_token(client, email)
    finally:
        from conduit.models.user import User
        from conduit.repositories import users

        with Session(get_engine()) as session:
            user_id = session.scalars(select(User.id).where(User.email == email)).one()
            users.delete_with_content(session, user_id)


@contextmanager
def _before_statement(action, pattern):
    """`pattern` ile eşleşen ilk SQL ifadesinden hemen önce `action` çalışır; `reached` bunu bildirir."""
    reached = threading.Event()
    lock = threading.Lock()

    def listener(conn, cursor, statement, parameters, context, executemany):
        if not re.search(pattern, statement.upper()):
            return
        with lock:
            if reached.is_set():
                return
            reached.set()
        action()

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", listener)
    try:
        yield reached
    finally:
        event.remove(engine, "before_cursor_execute", listener)


@pytest.mark.parametrize(
    "pattern",
    [r"UPDATE USERS\b", r"(DELETE FROM|UPDATE) PASSWORD_RESET_TOKENS\b"],
    ids=["password-write-fails", "token-write-fails"],
)
def test_failed_reset_changes_neither_password_nor_token(committed, record_property, pattern):
    record_property("wi", "add-password-reset#1.5")
    client, email, token = committed

    def fail():
        raise RuntimeError("test: yazma başarısız")

    with _before_statement(fail, pattern) as reached:
        failed = _reset(client, token)

    assert reached.is_set()
    assert failed.status_code == 500
    assert _login_status(client, email, PASSWORD) == 200
    assert _reset(client, token).status_code == 204
    assert _login_status(client, email, NEW_PASSWORD) == 200


def test_only_one_of_two_concurrent_resets_succeeds(committed, record_property):
    record_property("wi", "add-password-reset#1.5")
    client, email, token = committed
    release = threading.Event()
    passwords = ["first-password", "second-password"]

    def request(password):
        return _reset(TestClient(app, raise_server_exceptions=False), token, password)

    # İlk istek şifreyi yazmadan hemen önce beklerken ikincisi başlar.
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _before_statement(lambda: release.wait(15), r"UPDATE USERS\b") as reached:
            try:
                first = pool.submit(request, passwords[0])
                while not reached.is_set() and not first.done():
                    reached.wait(0.05)
                assert reached.is_set(), f"şifre yazılmadı: {first.result().status_code}"
                second = pool.submit(request, passwords[1])
                # İkinci istek ilkinin kilidini bekleyebilir; ilk istek en geç bir saniye sonra devam eder.
                wait([second], timeout=1)
            finally:
                release.set()
            responses = [first.result(timeout=30), second.result(timeout=30)]

    statuses = [response.status_code for response in responses]
    assert sorted(statuses) == [204, 422]
    assert responses[statuses.index(422)].json() == TOKEN_INVALID
    assert _login_status(client, email, passwords[statuses.index(204)]) == 200
    assert _login_status(client, email, passwords[statuses.index(422)]) == 401


# 1.6: `PUT /api/user` eski bağlantıları geçersiz kılar


@pytest.mark.parametrize("field", ["password", "email"])
def test_changing_password_or_email_invalidates_the_link(client, record_property, field):
    record_property("wi", "add-password-reset#1.6")
    email, headers = _register(client)
    other, _ = _register(client)
    token = _new_token(client, email)
    other_token = _new_token(client, other)
    value = {"password": "changed-password", "email": f"changed-{secrets.token_hex(6)}@jake.jake"}[field]

    assert client.put("/api/user", headers=headers, json={"user": {field: value}}).status_code == 200

    response = _reset(client, token)
    assert response.status_code == 422
    assert response.json() == TOKEN_INVALID
    assert _reset(client, other_token).status_code == 204


@pytest.mark.parametrize(
    ("changes", "status"),
    [
        ({"bio": "yeni bio"}, 200),
        ({"password": ""}, 422),
    ],
    ids=["other-field", "rejected-update"],
)
def test_link_survives_updates_that_change_neither_password_nor_email(client, record_property, changes, status):
    record_property("wi", "add-password-reset#1.6")
    email, headers = _register(client)
    token = _new_token(client, email)

    assert client.put("/api/user", headers=headers, json={"user": changes}).status_code == status

    assert _reset(client, token).status_code == 204


# 1.7: görevde sayılan durumlar


def test_token_is_still_valid_just_before_one_hour(client, session, record_property):
    record_property("wi", "add-password-reset#1.7")
    email, _ = _register(client)
    token = _new_token(client, email)
    _age_tokens(session, email, timedelta(minutes=59))

    assert _reset(client, token).status_code == 204


def test_token_older_than_one_hour_is_invalid(client, session, record_property):
    record_property("wi", "add-password-reset#1.7")
    email, _ = _register(client)
    token = _new_token(client, email)
    _age_tokens(session, email, timedelta(minutes=61))

    response = _reset(client, token)

    assert response.status_code == 422
    assert response.json() == TOKEN_INVALID
    assert _login_status(client, email, PASSWORD) == 200


@pytest.mark.parametrize("flag", [None, "0"], ids=["unset", "zero"])
def test_mailbox_endpoint_is_404_when_mailbox_is_off(client, monkeypatch, record_property, flag):
    record_property("wi", "add-password-reset#1.7")
    email, _ = _register(client)
    _new_token(client, email)
    if flag is None:
        monkeypatch.delenv("MAIL_TEST_MAILBOX")
    else:
        monkeypatch.setenv("MAIL_TEST_MAILBOX", flag)

    response = client.get("/api/test/mails", params={"to": email})

    assert response.status_code == 404


def test_token_of_deleted_account_is_invalid(client, record_property):
    record_property("wi", "add-password-reset#1.7")
    email, headers = _register(client)
    token = _new_token(client, email)
    deleted = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
    assert deleted.status_code == 204

    response = _reset(client, token)

    assert response.status_code == 422
    assert response.json() == TOKEN_INVALID


def test_token_cannot_be_used_twice(client, record_property):
    record_property("wi", "add-password-reset#1.7")
    email, _ = _register(client)
    token = _new_token(client, email)
    assert _reset(client, token).status_code == 204

    response = _reset(client, token, password="thirdpassword")

    assert response.status_code == 422
    assert response.json() == TOKEN_INVALID
    assert _login_status(client, email, NEW_PASSWORD) == 200
