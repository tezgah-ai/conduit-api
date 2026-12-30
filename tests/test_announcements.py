"""Duyurular: yayımlama, okuma, silme, bildirim, engel, tercih, dışa aktarma ve hesap silme."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, text

PASSWORD = "jakejake"
CHANGE = "add-follower-announcements"
LIMIT_REACHED = {"errors": {"announcement": ["daily limit reached"]}}
NOT_FOUND = {"errors": {"announcement": ["not found"]}}
FORBIDDEN = {"errors": {"announcement": ["forbidden"]}}
BLANK = {"errors": {"body": ["can't be blank"]}}
INVALID = {"errors": {"body": ["is invalid"]}}
TOO_LONG = {"errors": {"body": ["is too long (maximum is 280 characters)"]}}
TYPES = ("follow", "comment", "reply", "mention", "favorite", "article", "announcement", "recommendation", "goal")
ALL_ON = dict.fromkeys(TYPES, True)


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _pair(client):
    """`ali` yazar, `veli` onun takipçisidir."""
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _follow(client, veli, "ali")
    return ali, veli


def _post(client, headers, body):
    return client.post("/api/announcements", headers=headers, json={"announcement": {"body": body}})


def _publish(client, headers, body="duyuru"):
    response = _post(client, headers, body)
    assert response.status_code == 201, response.text
    return response.json()["announcement"]


def _delete(client, headers, announcement_id):
    return client.delete(f"/api/announcements/{announcement_id}", headers=headers)


def _latest(client, author="ali", headers=None):
    response = client.get("/api/announcements/latest", params={"author": author}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["announcement"]


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _announced(client, headers):
    """Kullanıcının duyuru bildirimlerinin metinleri."""
    items = _notifications(client, headers)["notifications"]
    return [item["announcement"]["body"] for item in items if item["type"] == "announcement"]


def _counts(client, headers):
    body = _notifications(client, headers)
    return body["notificationsCount"], body["unreadCount"]


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response


def _age(connection, duration):
    """Veritabanındaki bütün zamanları `duration` kadar geçmişe alır; test gerçek zamanı beklemez.

    Tablo ve sütun adlarını veritabanından okur. Değişiklik testin sonunda geri alınır.
    """
    query = text(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND data_type = 'timestamp with time zone'"
    )
    tables: dict[str, list[str]] = {}
    for table, column in connection.execute(query):
        tables.setdefault(table, []).append(column)
    for table, columns in tables.items():
        changes = ", ".join(f'"{column}" = "{column}" - :duration' for column in columns)
        connection.execute(text(f'UPDATE "{table}" SET {changes}'), {"duration": duration})


def _stored(connection, value):
    """`value` metnini herhangi bir sütununda taşıyan satır sayısı."""
    query = text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
    )
    return sum(
        connection.execute(
            text(f'SELECT count(*) FROM "{table}" AS r WHERE strpos(r::text, :value) > 0'), {"value": value}
        ).scalar_one()
        for table in connection.execute(query).scalars().all()
    )


# 1.2: yayımlama, doğrulama ve günlük sınır


def test_publish_returns_trimmed_announcement(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    headers = _register(client, "ali")

    response = _post(client, headers, " \n Bu hafta yazı yok\nHaftaya görüşürüz \n ")

    assert response.status_code == 201
    announcement = response.json()["announcement"]
    assert set(announcement) == {"id", "body", "createdAt"}
    assert announcement["body"] == "Bu hafta yazı yok\nHaftaya görüşürüz"
    assert type(announcement["id"]) is int
    assert datetime.fromisoformat(announcement["createdAt"]).utcoffset() is not None


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({}, BLANK),
        ({"announcement": {}}, BLANK),
        ({"announcement": {"body": None}}, BLANK),
        ({"announcement": {"body": ""}}, BLANK),
        ({"announcement": {"body": " \n\t "}}, BLANK),
        ({"announcement": {"body": 5}}, INVALID),
        ({"announcement": {"body": True}}, INVALID),
        ({"announcement": {"body": ["a"]}}, INVALID),
        ({"announcement": {"body": {}}}, INVALID),
        ({"announcement": {"body": "a" * 281}}, TOO_LONG),
    ],
    ids=["no-object", "no-body", "null", "empty", "spaces", "number", "bool", "list", "object", "too-long"],
)
def test_rejected_body_publishes_nothing_and_keeps_daily_right(client, record_property, payload, expected):
    record_property("wi", f"{CHANGE}#1.2")
    headers = _register(client, "ali")

    response = client.post("/api/announcements", headers=headers, json=payload)

    assert response.status_code == 422
    assert response.json() == expected
    assert _latest(client) is None
    assert _post(client, headers, "sonraki").status_code == 201


def test_length_is_counted_after_trimming(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    headers = _register(client, "ali")

    response = _post(client, headers, f"  {'ç' * 280}  ")

    assert response.status_code == 201
    assert response.json()["announcement"]["body"] == "ç" * 280


def test_body_is_validated_also_when_daily_limit_is_reached(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    headers = _register(client, "ali")
    _publish(client, headers)

    response = _post(client, headers, "a" * 281)

    assert response.status_code == 422
    assert response.json() == TOO_LONG


def test_second_announcement_is_refused_only_for_the_same_author(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    ali, veli = _pair(client)
    _publish(client, ali, "birinci")

    response = _post(client, ali, "ikinci")

    assert response.status_code == 422
    assert response.json() == LIMIT_REACHED
    assert _latest(client)["body"] == "birinci"
    assert _announced(client, veli) == ["birinci"]
    assert _post(client, veli, "velinin duyurusu").status_code == 201


@pytest.mark.parametrize(
    ("headers", "error"),
    [({}, "is missing"), ({"Authorization": "Token gecersiz"}, "is invalid")],
    ids=["missing", "invalid"],
)
def test_publish_requires_valid_token(client, record_property, headers, error):
    record_property("wi", f"{CHANGE}#1.2")

    response = client.post("/api/announcements", headers=headers, json={"announcement": {"body": "x"}})

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [error]}}


# 1.3: takipçi bildirimi


def test_only_current_followers_are_notified(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, veli = _pair(client)
    ayse, other, later = (_register(client, name) for name in ("ayse", "other", "later"))
    _follow(client, ayse, "ali")

    _publish(client, ali, "Bu hafta yazı yok")
    _follow(client, later, "ali")

    for follower in (veli, ayse):
        body = _notifications(client, follower)
        assert (body["notificationsCount"], body["unreadCount"]) == (1, 1)
        [notification] = body["notifications"]
        assert notification["type"] == "announcement"
        assert notification["actor"]["username"] == "ali"
        assert notification["article"] is None
        assert notification["announcement"]["body"] == "Bu hafta yazı yok"
        assert notification["read"] is False
    for person in (other, later, ali):
        assert _announced(client, person) == []


def test_follower_with_disabled_announcement_is_not_notified_but_can_read(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, veli = _pair(client)
    off = {"user": {"notificationPreferences": {"announcement": False}}}
    assert client.put("/api/user", headers=veli, json=off).status_code == 200

    _publish(client, ali, "duyuru metni")

    assert _counts(client, veli) == (0, 0)
    assert _latest(client, headers=veli)["body"] == "duyuru metni"


def test_failed_notification_leaves_no_announcement(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, veli = _pair(client)

    def fail(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO NOTIFICATIONS" in statement.upper():
            raise RuntimeError("bildirim yazılamadı")

    event.listen(connection, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="bildirim yazılamadı"):
            _post(client, ali, "yarım kalan")
    finally:
        event.remove(connection, "before_cursor_execute", fail)

    assert _latest(client) is None
    assert _announced(client, veli) == []
    assert _post(client, ali, "yeniden").status_code == 201


# 1.4: son duyuruyu okuma ve silme


def test_latest_is_public_and_null_without_announcement(client, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali = _register(client, "ali")
    _register(client, "veli")
    published = _publish(client, ali, "herkese açık")

    latest = _latest(client)

    assert (latest["id"], latest["body"]) == (published["id"], "herkese açık")
    assert datetime.fromisoformat(latest["createdAt"]) == datetime.fromisoformat(published["createdAt"])
    assert _latest(client, "veli") is None


def test_latest_of_unknown_user_is_not_found(client, record_property):
    record_property("wi", f"{CHANGE}#1.4")

    response = client.get("/api/announcements/latest", params={"author": "nobody-1f3a"})

    assert response.status_code == 404
    assert response.json() == {"errors": {"profile": ["not found"]}}


def test_delete_removes_announcement_and_only_its_notifications(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, veli = _pair(client)
    ayse = _register(client, "ayse")
    _follow(client, veli, "ayse")
    _publish(client, ayse, "aysenin duyurusu")
    announcement = _publish(client, ali, "alinin duyurusu")

    response = _delete(client, ali, announcement["id"])

    assert response.status_code == 204
    assert _latest(client) is None
    assert _announced(client, veli) == ["aysenin duyurusu"]
    assert _counts(client, veli) == (1, 1)
    again = _delete(client, ali, announcement["id"])
    assert again.status_code == 404
    assert again.json() == NOT_FOUND
    other = _delete(client, veli, announcement["id"])
    assert other.status_code == 404
    assert other.json() == NOT_FOUND


def test_delete_of_someone_elses_announcement_is_forbidden(client, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    ali, veli = _pair(client)
    announcement = _publish(client, ali, "kalacak")

    response = _delete(client, veli, announcement["id"])

    assert response.status_code == 403
    assert response.json() == FORBIDDEN
    assert _latest(client)["body"] == "kalacak"
    assert _announced(client, veli) == ["kalacak"]


@pytest.mark.parametrize(
    "announcement_id", ["abc", "1.5", "0", "-1", "999999999", "2147483648", "99999999999999999999"]
)
def test_delete_of_unknown_id_is_not_found(client, record_property, announcement_id):
    record_property("wi", f"{CHANGE}#1.4")
    headers = _register(client, "ali")

    response = _delete(client, headers, announcement_id)

    assert response.status_code == 404
    assert response.json() == NOT_FOUND


@pytest.mark.parametrize(
    ("headers", "error"),
    [({}, "is missing"), ({"Authorization": "Token gecersiz"}, "is invalid")],
    ids=["missing", "invalid"],
)
def test_delete_requires_valid_token(client, record_property, headers, error):
    record_property("wi", f"{CHANGE}#1.4")
    announcement = _publish(client, _register(client, "ali"))

    response = client.delete(f"/api/announcements/{announcement['id']}", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [error]}}
    assert _latest(client) is not None


def test_deleted_announcement_still_counts_for_daily_limit(client, record_property):
    record_property("wi", f"{CHANGE}#1.4")
    headers = _register(client, "ali")
    assert _delete(client, headers, _publish(client, headers)["id"]).status_code == 204

    response = _post(client, headers, "yeni")

    assert response.status_code == 422
    assert response.json() == LIMIT_REACHED


# 1.5: engellenen kullanıcıdan gizleme


def test_blocked_user_does_not_see_announcement_until_unblocked(client, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    ali, veli = _pair(client)
    ayse = _register(client, "ayse")
    _follow(client, veli, "ayse")
    _publish(client, ayse, "aysenin duyurusu")
    _publish(client, ali, "alinin duyurusu")
    assert client.post("/api/profiles/veli/block", headers=ali).status_code == 200

    assert _latest(client, headers=veli) is None
    assert _latest(client, headers=ayse)["body"] == "alinin duyurusu"
    assert _latest(client, headers=ali)["body"] == "alinin duyurusu"
    assert _latest(client)["body"] == "alinin duyurusu"
    assert _announced(client, veli) == ["aysenin duyurusu"]
    assert _counts(client, veli) == (1, 1)
    exported = _export(client, veli).json()["notifications"]
    assert [item["actor"] for item in exported if item["type"] == "announcement"] == ["ayse"]
    # Gizlenen bildirim okunmuş yapılmaz.
    assert client.post("/api/notifications/read", headers=veli).status_code == 200

    assert client.delete("/api/profiles/veli/block", headers=ali).status_code == 200

    assert _latest(client, headers=veli)["body"] == "alinin duyurusu"
    assert sorted(_announced(client, veli)) == ["alinin duyurusu", "aysenin duyurusu"]
    assert _counts(client, veli) == (2, 1)


# 1.6: tercih, dışa aktarma ve hesap silme


def test_announcement_preference_is_on_by_default_and_changes_alone(client, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    headers = _register(client, "ali")
    assert client.get("/api/user", headers=headers).json()["user"]["notificationPreferences"] == ALL_ON

    off = {"user": {"notificationPreferences": {"announcement": False}}}
    response = client.put("/api/user", headers=headers, json=off)

    expected = {**ALL_ON, "announcement": False}
    assert response.status_code == 200
    assert response.json()["user"]["notificationPreferences"] == expected
    assert _export(client, headers).json()["notificationPreferences"] == expected


@pytest.mark.parametrize("value", [None, "false", 0], ids=["null", "text", "number"])
def test_announcement_preference_must_be_boolean(client, record_property, value):
    record_property("wi", f"{CHANGE}#1.6")
    headers = _register(client, "ali")

    changed = {"user": {"notificationPreferences": {"announcement": value}}}
    response = client.put("/api/user", headers=headers, json=changed)

    assert response.status_code == 422
    assert response.json() == {"errors": {"notificationPreferences": ["is invalid"]}}
    assert client.get("/api/user", headers=headers).json()["user"]["notificationPreferences"] == ALL_ON


def test_export_has_only_own_undeleted_announcements(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    ali, ayse = _register(client, "ali"), _register(client, "ayse")
    _follow(client, ali, "ayse")
    assert _export(client, ali).json()["announcements"] == []
    _publish(client, ayse, "aysenin gizli duyurusu")
    deleted = _publish(client, ali, "silinen duyuru")
    assert _delete(client, ali, deleted["id"]).status_code == 204
    _age(connection, timedelta(hours=25))
    kept = _publish(client, ali, "kalan duyuru")

    response = _export(client, ali)

    [item] = response.json()["announcements"]
    assert set(item) == {"body", "createdAt"}
    assert item["body"] == "kalan duyuru"
    assert datetime.fromisoformat(item["createdAt"]) == datetime.fromisoformat(kept["createdAt"])
    # `ayse`nin metni, `ali`ye gelen bildirim üzerinden de dışa aktarılmaz.
    assert "aysenin gizli duyurusu" not in response.text


def test_account_deletion_removes_announcements_and_notifications(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    ali, veli = _pair(client)
    deleted = _publish(client, ali, "silinmiş duyuru")
    assert _delete(client, ali, deleted["id"]).status_code == 204
    _age(connection, timedelta(hours=25))
    _publish(client, ali, "hesapla-silinecek-duyuru")
    assert _stored(connection, "hesapla-silinecek-duyuru") > 0

    response = client.request("DELETE", "/api/user", headers=ali, json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _counts(client, veli) == (0, 0)
    assert _stored(connection, "hesapla-silinecek-duyuru") == 0


# 1.7: görevde sayılan durumlar


def test_new_announcement_is_allowed_only_after_24_hours(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.7")
    headers = _register(client, "ali")
    _publish(client, headers, "birinci")

    _age(connection, timedelta(hours=23, minutes=59))
    early = _post(client, headers, "erken")
    _age(connection, timedelta(minutes=2))
    on_time = _post(client, headers, "ikinci")

    assert early.status_code == 422
    assert early.json() == LIMIT_REACHED
    assert on_time.status_code == 201


def test_latest_is_newest_and_old_one_does_not_return_after_delete(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.7")
    headers = _register(client, "ali")
    _publish(client, headers, "eski")
    _age(connection, timedelta(hours=25))
    newest = _publish(client, headers, "yeni")
    assert _latest(client)["body"] == "yeni"

    assert _delete(client, headers, newest["id"]).status_code == 204

    assert _latest(client) is None


def test_export_lists_newest_announcement_first(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.7")
    headers = _register(client, "ali")
    for body in ("birinci", "ikinci", "üçüncü"):
        _publish(client, headers, body)
        _age(connection, timedelta(hours=25))

    exported = _export(client, headers).json()["announcements"]

    assert [item["body"] for item in exported] == ["üçüncü", "ikinci", "birinci"]


def test_text_of_deleted_announcement_is_not_kept_in_database(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.7")
    ali, _ = _pair(client)
    announcement = _publish(client, ali, "veritabaninda-kalmamali")
    assert _stored(connection, "veritabaninda-kalmamali") > 0

    assert _delete(client, ali, announcement["id"]).status_code == 204

    assert _stored(connection, "veritabaninda-kalmamali") == 0
