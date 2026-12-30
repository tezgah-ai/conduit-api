"""Yazı önerileri: gönderme, alıcı listesi, bildirim, günlük sınır, dışa aktarma ve silme."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

PASSWORD = "jakejake"
CHANGE = "add-article-recommendations"
FUTURE = "2099-01-15T12:30:00Z"
NOT_FOLLOWER = {"errors": {"recipient": ["not a follower"]}}
ALREADY_SENT = {"errors": {"recommendation": ["already sent"]}}
LIMIT_REACHED = {"errors": {"recommendation": ["daily limit reached"]}}
NO_ARTICLE = {"errors": {"article": ["not found"]}}
BLANK = {"errors": {"recipient": ["can't be blank"]}}
INVALID_RECIPIENT = {"errors": {"recipient": ["is invalid"]}}
INVALID_NOTE = {"errors": {"note": ["is invalid"]}}
LONG_NOTE = {"errors": {"note": ["is too long (maximum is 280 characters)"]}}


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _pair(client):
    """`ali` gönderen, `veli` onun takipçisidir."""
    ali, veli = _register(client, "ali"), _register(client, "veli")
    _follow(client, veli, "ali")
    return ali, veli


def _article(client, headers, title="Makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201, response.text
    return response.json()["article"]["slug"]


def _articles(client, headers, count):
    return [_article(client, headers, f"Makale {number}") for number in range(count)]


def _path(slug):
    return f"/api/articles/{slug}/recommendations"


def _post(client, headers, slug, payload):
    return client.post(_path(slug), headers=headers, json=payload)


def _recommend(client, headers, slug, recipient="veli", **fields):
    return _post(client, headers, slug, {"recommendation": {"recipient": recipient, **fields}})


def _sent(client, headers, slug, recipient="veli", **fields):
    response = _recommend(client, headers, slug, recipient, **fields)
    assert response.status_code == 201, response.text
    return response.json()["recommendation"]


def _followers(client, headers, slug):
    response = client.get(_path(slug), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["followers"]


def _notifications(client, headers):
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    return response.json()


def _recommended(client, headers):
    """Kullanıcının öneri bildirimleri."""
    return [item for item in _notifications(client, headers)["notifications"] if item["type"] == "recommendation"]


def _counts(client, headers):
    body = _notifications(client, headers)
    return body["notificationsCount"], body["unreadCount"]


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def _turn(client, headers, enabled):
    changed = {"user": {"notificationPreferences": {"recommendation": enabled}}}
    response = client.put("/api/user", headers=headers, json=changed)
    assert response.status_code == 200, response.text
    return response.json()["user"]["notificationPreferences"]


def _delete_account(client, headers):
    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
    assert response.status_code == 204, response.text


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


# 1.1: kaydın tekilliği ve ömrü


def test_uniqueness_is_per_sender_recipient_and_article(client, record_property):
    record_property("wi", f"{CHANGE}#1.1")
    ali, veli = _pair(client)
    ayse, can = _register(client, "ayse"), _register(client, "can")
    _follow(client, ayse, "ali")
    _follow(client, veli, "can")
    first, second = _articles(client, ali, 2)
    _sent(client, ali, first)

    _sent(client, ali, first, "ayse")
    _sent(client, ali, second)
    _sent(client, can, first)

    items = _recommended(client, veli)
    assert sorted((item["actor"]["username"], item["article"]["slug"]) for item in items) == sorted(
        [("ali", first), ("ali", second), ("can", first)]
    )


@pytest.mark.parametrize("deleted", ["sender", "recipient", "author"])
def test_account_deletion_removes_recommendation_and_note(client, connection, record_property, deleted):
    record_property("wi", f"{CHANGE}#1.1")
    ali, veli = _pair(client)
    author = _register(client, "yazar")
    slug = _article(client, author)
    _sent(client, ali, slug, note="hesapla-silinecek-not")
    assert _stored(connection, "hesapla-silinecek-not") > 0

    _delete_account(client, {"sender": ali, "recipient": veli, "author": author}[deleted])

    assert _stored(connection, "hesapla-silinecek-not") == 0
    if deleted != "recipient":
        assert _counts(client, veli) == (0, 0)
    if deleted != "sender":
        assert _export(client, ali)["recommendations"] == []


def test_deleted_article_hides_recommendation_and_restore_brings_it_back(client, record_property):
    record_property("wi", f"{CHANGE}#1.1")
    ali, veli = _pair(client)
    slug = _article(client, ali)
    _sent(client, ali, slug, note="not")

    assert client.delete(f"/api/articles/{slug}", headers=ali).status_code == 204

    assert _counts(client, veli) == (0, 0)
    assert _export(client, ali)["recommendations"] == []

    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=ali).status_code == 200

    # Makale bildirimi ve öneri bildirimi.
    assert _counts(client, veli) == (2, 2)
    assert [item["note"] for item in _export(client, ali)["recommendations"]] == ["not"]
    assert _recommend(client, ali, slug).json() == ALREADY_SENT


def test_purged_article_removes_recommendation_and_notification(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.1")
    ali, veli = _pair(client)
    slug = _article(client, ali)
    _sent(client, ali, slug, note="kalici-silinecek-not")
    assert client.delete(f"/api/articles/{slug}", headers=ali).status_code == 204
    assert _stored(connection, "kalici-silinecek-not") > 0

    assert client.delete(f"/api/user/deleted-articles/{slug}", headers=ali).status_code == 204

    assert _stored(connection, "kalici-silinecek-not") == 0
    assert _counts(client, veli) == (0, 0)


# 1.2: bildirim türü ve tercih


def test_recommendation_preference_is_on_by_default_and_changes_alone(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    headers = _register(client, "ali")
    before = client.get("/api/user", headers=headers).json()["user"]["notificationPreferences"]
    assert before["recommendation"] is True

    changed = _turn(client, headers, False)

    assert changed == {**before, "recommendation": False}
    assert _export(client, headers)["notificationPreferences"] == changed


@pytest.mark.parametrize("value", [None, "false", 0], ids=["null", "text", "number"])
def test_recommendation_preference_must_be_boolean(client, record_property, value):
    record_property("wi", f"{CHANGE}#1.2")
    headers = _register(client, "ali")

    changed = {"user": {"notificationPreferences": {"recommendation": value}}}
    response = client.put("/api/user", headers=headers, json=changed)

    assert response.status_code == 422
    assert response.json() == {"errors": {"notificationPreferences": ["is invalid"]}}


def test_disabled_recommendation_is_accepted_without_notification_or_backfill(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    ali, veli = _pair(client)
    slug = _article(client, ali)
    _turn(client, veli, False)

    response = _recommend(client, ali, slug, note="not")

    assert response.status_code == 201
    assert set(response.json()["recommendation"]) == {"recipient", "note", "createdAt"}
    assert _followers(client, ali, slug) == [{"username": "veli", "image": None, "recommended": True}]
    _turn(client, veli, True)
    assert _recommended(client, veli) == []
    assert _recommend(client, ali, slug).json() == ALREADY_SENT


def test_disabled_recommendation_counts_toward_daily_limit(client, record_property):
    record_property("wi", f"{CHANGE}#1.2")
    ali, veli = _pair(client)
    slugs = _articles(client, ali, 11)
    _turn(client, veli, False)
    for slug in slugs[:10]:
        _sent(client, ali, slug)

    response = _recommend(client, ali, slugs[10])

    assert response.status_code == 422
    assert response.json() == LIMIT_REACHED


# 1.3: endpoint'ler


def test_send_returns_trimmed_recommendation(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)
    slug = _article(client, ali)

    response = _recommend(client, ali, slug, note=" \n birinci\nikinci \t ")

    assert response.status_code == 201
    recommendation = response.json()["recommendation"]
    assert set(recommendation) == {"recipient", "note", "createdAt"}
    assert (recommendation["recipient"], recommendation["note"]) == ("veli", "birinci\nikinci")
    assert datetime.fromisoformat(recommendation["createdAt"]).utcoffset() is not None


@pytest.mark.parametrize("fields", [{}, {"note": None}, {"note": ""}, {"note": " \n "}])
def test_missing_or_empty_note_is_null(client, record_property, fields):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)

    assert _sent(client, ali, _article(client, ali), **fields)["note"] is None


def test_note_length_is_counted_after_trimming(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)

    assert _sent(client, ali, _article(client, ali), note=f"  {'ç' * 280}  ")["note"] == "ç" * 280


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({}, BLANK),
        ({"recommendation": {}}, BLANK),
        ({"recommendation": {"recipient": None}}, BLANK),
        ({"recommendation": {"recipient": ""}}, BLANK),
        ({"recommendation": {"recipient": 5}}, INVALID_RECIPIENT),
        ({"recommendation": {"recipient": True}}, INVALID_RECIPIENT),
        ({"recommendation": {"recipient": ["veli"]}}, INVALID_RECIPIENT),
        ({"recommendation": {"recipient": {}}}, INVALID_RECIPIENT),
        ({"recommendation": {"recipient": "veli", "note": 5}}, INVALID_NOTE),
        ({"recommendation": {"recipient": "veli", "note": False}}, INVALID_NOTE),
        ({"recommendation": {"recipient": "veli", "note": ["a"]}}, INVALID_NOTE),
        ({"recommendation": {"recipient": "veli", "note": "a" * 281}}, LONG_NOTE),
        # Alan doğrulaması takipçi kontrolünden önce yapılır.
        ({"recommendation": {"recipient": "yok-7c1e", "note": "a" * 281}}, LONG_NOTE),
    ],
    ids=["no-object", "no-recipient", "null", "empty", "number", "bool", "list", "object", "note-number",
         "note-bool", "note-list", "too-long", "before-follower-check"],
)
def test_invalid_fields_send_nothing(client, record_property, payload, expected):
    record_property("wi", f"{CHANGE}#1.3")
    ali, veli = _pair(client)
    slug = _article(client, ali)

    response = _post(client, ali, slug, payload)

    assert response.status_code == 422
    assert response.json() == expected
    assert _recommended(client, veli) == []
    assert _recommend(client, ali, slug).status_code == 201


@pytest.mark.parametrize("recipient", ["yabanci", "ali", "yok-7c1e", "a\x00b"], ids=["other", "self", "missing", "nul"])
def test_only_followers_can_receive(client, record_property, recipient):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)
    _register(client, "yabanci")
    # `ali` kendini takip edebilse de kendine öneremez.
    client.post("/api/profiles/ali/follow", headers=ali)

    response = _recommend(client, ali, _article(client, ali), recipient)

    assert response.status_code == 422
    assert response.json() == NOT_FOLLOWER


@pytest.mark.parametrize("blocker", ["ali", "veli"])
def test_blocked_pair_gets_not_a_follower(client, record_property, blocker):
    record_property("wi", f"{CHANGE}#1.3")
    ali, veli = _pair(client)
    slug = _article(client, ali)
    headers, other = (ali, "veli") if blocker == "ali" else (veli, "ali")
    assert client.post(f"/api/profiles/{other}/block", headers=headers).status_code == 200

    response = _recommend(client, ali, slug)

    assert response.status_code == 422
    assert response.json() == NOT_FOLLOWER
    assert _recommended(client, veli) == []


def test_follower_check_comes_before_once_rule(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, veli = _pair(client)
    slug = _article(client, ali)
    _sent(client, ali, slug)
    assert client.delete("/api/profiles/ali/follow", headers=veli).status_code == 200

    response = _recommend(client, ali, slug)

    assert response.status_code == 422
    assert response.json() == NOT_FOLLOWER


def test_once_rule_comes_before_daily_limit(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)
    slugs = _articles(client, ali, 10)
    for slug in slugs:
        _sent(client, ali, slug)

    response = _recommend(client, ali, slugs[0], note="yeni not")

    assert response.status_code == 422
    assert response.json() == ALREADY_SENT


def test_rejected_requests_do_not_count_and_limit_is_per_sender(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, veli = _pair(client)
    ayse = _register(client, "ayse")
    _follow(client, veli, "ayse")
    _follow(client, ayse, "ali")
    slugs = _articles(client, ali, 6)
    pairs = [(slug, name) for slug in slugs for name in ("veli", "ayse")]
    for slug, name in pairs[:9]:
        _sent(client, ali, slug, name)

    assert _recommend(client, ali, *pairs[0]).json() == ALREADY_SENT
    assert _recommend(client, ali, slugs[5], "yok-7c1e").json() == NOT_FOLLOWER
    assert _recommend(client, ali, slugs[5], note="a" * 281).json() == LONG_NOTE
    assert _recommend(client, ali, *pairs[9]).status_code == 201
    response = _recommend(client, ali, *pairs[10])

    assert response.status_code == 422
    assert response.json() == LIMIT_REACHED
    assert _recommend(client, ayse, slugs[0]).status_code == 201


@pytest.mark.parametrize("state", ["draft", "scheduled", "deleted", "missing", "nul"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_unavailable_article_is_not_found_also_for_author(client, record_property, method, state):
    record_property("wi", f"{CHANGE}#1.3")
    ali, _ = _pair(client)
    if state == "draft":
        slug = _article(client, ali, draft=True)
    elif state == "scheduled":
        slug = _article(client, ali, publishAt=FUTURE)
    elif state == "deleted":
        slug = _article(client, ali)
        assert client.delete(f"/api/articles/{slug}", headers=ali).status_code == 204
    else:
        slug = "yok-7c1e" if state == "missing" else "a%00b"

    # Gövde geçersizdir: makale kontrolü alan doğrulamasından önce yapılır.
    response = client.request(method, _path(slug), headers=ali, json={} if method == "POST" else None)

    assert response.status_code == 404
    assert response.json() == NO_ARTICLE


@pytest.mark.parametrize(
    ("headers", "error"),
    [({}, "is missing"), ({"Authorization": "Token gecersiz"}, "is invalid")],
    ids=["missing", "invalid"],
)
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_token_is_checked_before_article(client, record_property, method, headers, error):
    record_property("wi", f"{CHANGE}#1.3")

    response = client.request(method, _path("yok-7c1e"), headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [error]}}


def test_follower_list_is_sorted_and_marks_own_recommendations_of_article(client, record_property):
    record_property("wi", f"{CHANGE}#1.3")
    ali, can = _register(client, "ali"), _register(client, "can")
    first, second = _articles(client, can, 2)
    assert _followers(client, ali, first) == []
    for name in ("zeynep", "ayse", "veli"):
        follower = _register(client, name)
        _follow(client, follower, "ali")
        _follow(client, follower, "can")
        if name == "ayse":
            image = {"user": {"image": "https://example.com/ayse.png"}}
            assert client.put("/api/user", headers=follower, json=image).status_code == 200
    _sent(client, ali, first, "veli")
    _sent(client, ali, second, "ayse")
    _sent(client, can, first, "zeynep")

    assert _followers(client, ali, first) == [
        {"username": "ayse", "image": "https://example.com/ayse.png", "recommended": False},
        {"username": "veli", "image": None, "recommended": True},
        {"username": "zeynep", "image": None, "recommended": False},
    ]


# 1.5: 24 saatlik pencere


def test_recommendations_older_than_24_hours_do_not_count(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    ali, _ = _pair(client)
    slugs = _articles(client, ali, 11)
    for slug in slugs[:10]:
        _sent(client, ali, slug)

    _age(connection, timedelta(hours=23, minutes=59))
    early = _recommend(client, ali, slugs[10])
    _age(connection, timedelta(minutes=2))
    on_time = _recommend(client, ali, slugs[10])

    assert early.status_code == 422
    assert early.json() == LIMIT_REACHED
    assert on_time.status_code == 201
    # Bir kez kuralı süreyle dolmaz.
    assert _recommend(client, ali, slugs[0]).json() == ALREADY_SENT


def test_daily_limit_is_a_rolling_window(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.5")
    ali, _ = _pair(client)
    slugs = _articles(client, ali, 16)
    for slug in slugs[:5]:
        _sent(client, ali, slug)
    _age(connection, timedelta(hours=13))
    for slug in slugs[5:10]:
        _sent(client, ali, slug)
    _age(connection, timedelta(hours=12))

    for slug in slugs[10:15]:
        _sent(client, ali, slug)
    response = _recommend(client, ali, slugs[15])

    assert response.status_code == 422
    assert response.json() == LIMIT_REACHED


# 1.6: bildirim cevabı


@pytest.mark.parametrize("note", ["<b>bak</b>", None], ids=["note", "no-note"])
def test_notification_carries_recommendation_note(client, record_property, note):
    record_property("wi", f"{CHANGE}#1.6")
    ali, veli = _pair(client)
    # Başka yazarın makalesi: `veli`ye yayım bildirimi gitmez.
    slug = _article(client, _register(client, "yazar"), "Başlık")

    _sent(client, ali, slug, note=note)

    body = _notifications(client, veli)
    assert (body["notificationsCount"], body["unreadCount"]) == (1, 1)
    [notification] = body["notifications"]
    assert notification["type"] == "recommendation"
    assert notification["actor"]["username"] == "ali"
    assert notification["article"] == {"slug": slug, "title": "Başlık"}
    assert notification["recommendation"] == {"note": note}
    assert notification["read"] is False
    assert _recommended(client, ali) == []


def test_other_notification_types_have_no_recommendation(client, record_property):
    record_property("wi", f"{CHANGE}#1.6")
    ali, veli = _pair(client)
    _sent(client, ali, _article(client, ali))

    items = _notifications(client, ali)["notifications"] + _notifications(client, veli)["notifications"]

    assert sorted(item["type"] for item in items) == ["article", "follow", "recommendation"]
    assert [("recommendation" in item) for item in items] == [item["type"] == "recommendation" for item in items]


# 1.7: dışa aktarma


def test_export_lists_own_recommendations_oldest_first(client, connection, record_property):
    record_property("wi", f"{CHANGE}#1.7")
    ali, veli = _pair(client)
    ayse = _register(client, "ayse")
    _follow(client, ayse, "ali")
    _follow(client, ali, "veli")
    first = _article(client, ali, "Birinci")
    second = _article(client, veli, "İkinci")
    assert _export(client, ali)["recommendations"] == []
    sent = []
    for slug, name, note in ((second, "veli", "b"), (first, "ayse", None), (first, "veli", "a")):
        sent.append(_sent(client, ali, slug, name, note=note))
        _age(connection, timedelta(hours=1))
    _sent(client, veli, first, "ali", note="velinin-notu")
    # Takip bırakılsa da gönderilmiş öneri dosyada kalır.
    assert client.delete("/api/profiles/ali/follow", headers=ayse).status_code == 200

    exported = _export(client, ali)["recommendations"]

    assert [set(item) for item in exported] == [{"recipient", "note", "createdAt", "article"}] * 3
    assert [(item["recipient"], item["note"], item["article"]) for item in exported] == [
        ("veli", "b", {"slug": second, "title": "İkinci"}),
        ("ayse", None, {"slug": first, "title": "Birinci"}),
        ("veli", "a", {"slug": first, "title": "Birinci"}),
    ]
    times = [datetime.fromisoformat(item["createdAt"]) for item in exported]
    assert times == sorted(times)
    assert times[-1] == datetime.fromisoformat(sent[-1]["createdAt"]) - timedelta(hours=1)
