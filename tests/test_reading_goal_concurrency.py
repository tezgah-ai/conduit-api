"""Okuma hedefi isteği sürerken hesabın silinmesi."""
import re
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select

from conduit.core.database import get_engine
from conduit.main import app
from conduit.models.user import User

PATH = "/api/user/reading-goal"
PASSWORD = "jakejake"


@pytest.fixture
def committed():
    """Commit edilen veri: hedefi `3` olan bir kullanıcı. Sunucu hatası status olarak döner."""
    client = TestClient(app, raise_server_exceptions=False)
    username = f"goal-{secrets.token_hex(6)}"
    try:
        user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
        response = client.post("/api/users", json={"user": user})
        assert response.status_code == 201
        headers = {"Authorization": f"Token {response.json()['user']['token']}"}
        yield client, headers, username
    finally:
        with get_engine().begin() as conn:
            conn.execute(delete(User).where(User.username == username))


def _request_while_account_is_deleted(client, method, headers, username, body):
    """İstek kullanıcıyı ilk okuduktan hemen sonra hesabı başka bir bağlantıdan siler."""
    engine = get_engine()
    fired = []

    def remove(conn, cursor, statement, parameters, context, executemany):
        sql = statement.lower()
        if fired or not sql.lstrip().startswith("select") or not re.search(r"\bfrom users\b", sql):
            return
        fired.append(True)
        with engine.begin() as rival:
            assert rival.execute(select(User.id).where(User.username == username)).first() is not None
            rival.execute(delete(User).where(User.username == username))

    event.listen(engine, "after_cursor_execute", remove)
    try:
        response = client.request(method, PATH, headers=headers, json=body)
    finally:
        event.remove(engine, "after_cursor_execute", remove)
    assert fired == [True]
    return response


@pytest.mark.parametrize(("method", "body"), [("PUT", {"goal": 5}), ("DELETE", None)], ids=["put", "delete"])
def test_account_deleted_before_goal_is_written_gives_401(committed, record_property, method, body):
    record_property("wi", "add-weekly-reading-goal#1.3")
    client, headers, username = committed
    assert client.put(PATH, headers=headers, json={"goal": 3}).status_code == 200

    response = _request_while_account_is_deleted(client, method, headers, username, body)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": ["is invalid"]}}


def test_account_deleted_while_goal_is_read_gives_no_server_error(committed, record_property):
    record_property("wi", "add-weekly-reading-goal#1.3")
    client, headers, username = committed
    assert client.put(PATH, headers=headers, json={"goal": 3}).status_code == 200

    response = _request_while_account_is_deleted(client, "GET", headers, username, None)

    # Okuma silmeden önceki durumu ya da silmeden sonraki 401'i döner.
    assert response.status_code in (200, 401)
