"""Dışa aktarma: `GET /api/user/export`."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, text, update

from conduit.models.article import Article
from conduit.models.comment import Comment
from conduit.models.notification import Notification
from conduit.models.user import User

PASSWORD = "cok-gizli-sifre-42"
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
FIELDS = {
    "exportedAt",
    "user",
    "articles",
    "comments",
    "favorites",
    "following",
    "followers",
    "blockedUsers",
    "notifications",
    "readArticles",
    "readLaterArticles",
    "readingProgress",
    "pinnedArticle",
    "hideCovers",
    "likedComments",
    "followedTags",
    "mutedTags",
    "mutedAuthors",
    "notificationPreferences",
    "lists",
    "commentReports",
    "articleNotes",
    "pollVotes",
    "typoSuggestions",
    "highlights",
    "announcements",
    "readingHistory",
    "keepReadingHistory",
    "recommendations",
    "weeklyReadingGoal",
    "links",
    "reactions",
    "savedSearches",
<<<<<<< HEAD
    "askedQuestions",
    "receivedQuestions",
=======
    "followGroups",
>>>>>>> origin/main
}
LISTS = (
    "followGroups",
    "savedSearches",
    "mutedAuthors",
    "links",
    "reactions",
    "recommendations",
    "readingHistory",
    "announcements",
    "highlights",
    "pollVotes",
    "lists",
    "articles",
    "comments",
    "favorites",
    "following",
    "followers",
    "blockedUsers",
    "notifications",
    "readArticles",
    "readLaterArticles",
    "readingProgress",
)
ARTICLE_FIELDS = (
    "slug",
    "title",
    "description",
    "body",
    "tagList",
    "draft",
    "publishAt",
    "commentsClosed",
    "createdAt",
    "updatedAt",
)
COMMENT_FIELDS = ("id", "body", "createdAt", "updatedAt", "editedAt", "hidden")
FUTURE = "2099-01-15T12:30:00Z"


def _register(client, username="ali"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title, **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _comment(client, headers, slug, body="yorum"):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    return response.json()["comment"]


def _follow(client, headers, username):
    assert client.post(f"/api/profiles/{username}/follow", headers=headers).status_code == 200


def _block(client, headers, username):
    assert client.post(f"/api/profiles/{username}/block", headers=headers).status_code == 200


def _favorite(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/favorite", headers=headers).status_code == 200


def _read(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/reads", headers=headers).status_code == 204


def _pin(client, headers, slug):
    assert client.post(f"/api/articles/{slug}/pin", headers=headers).status_code == 200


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


def _export(client, headers):
    response = client.get("/api/user/export", headers=headers)
    assert response.status_code == 200
    return response.json()


def _ref(article):
    return {"slug": article["slug"], "title": article["title"]}


def _by_slug(items):
    return sorted(items, key=lambda item: item["slug"])


def _time(value):
    return None if value is None else datetime.fromisoformat(value)


def _comparable(item, fields):
    """Zaman alanlarını an olarak karşılaştırır; yazım biçimi önemli değildir."""
    return {name: _time(item[name]) if name.endswith("At") else item[name] for name in fields}


# 1.1: endpoint ve içerik alanları


def test_export_of_new_user_has_every_field_and_empty_lists(client, record_property):
    record_property("wi", "add-data-export#1.1")
    headers = _register(client)
    before = datetime.now(UTC)

    body = _export(client, headers)

    assert set(body) == FIELDS
    assert body["user"] == {"username": "ali", "email": "ali@jake.jake", "bio": None, "image": None}
    assert before <= datetime.fromisoformat(body["exportedAt"]) <= datetime.now(UTC)
    assert {name: body[name] for name in LISTS} == {name: [] for name in LISTS}
    assert body["pinnedArticle"] is None


def test_export_has_profile_without_password_hash_or_token(client, session, record_property):
    record_property("wi", "add-data-export#1.1")
    headers = _register(client)
    profile = {"bio": "merhaba", "image": "https://example.com/ali.png"}
    assert client.put("/api/user", headers=headers, json={"user": profile}).status_code == 200
    password_hash = session.scalars(select(User.password_hash).where(User.username == "ali")).one()

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 200
    assert response.json()["user"] == {"username": "ali", "email": "ali@jake.jake", **profile}
    assert PASSWORD not in response.text
    assert password_hash not in response.text
    assert headers["Authorization"].removeprefix("Token ") not in response.text


def test_export_has_all_own_articles_with_their_values(client, record_property):
    record_property("wi", "add-data-export#1.1")
    headers = _register(client)
    published = _article(client, headers, "yayımlanmış", description="açıklama", body="gövde", tagList=["z", "a"])
    assert client.post(f"/api/articles/{published['slug']}/comment-lock", headers=headers).status_code == 200
    draft = _article(client, headers, "taslak", draft=True)
    scheduled = _article(client, headers, "zamanlanmış", publishAt=FUTURE)
    expected = [
        client.get(f"/api/articles/{article['slug']}", headers=headers).json()["article"]
        for article in (published, draft, scheduled)
    ]

    exported = _export(client, headers)["articles"]

    assert [_comparable(item, ARTICLE_FIELDS) for item in _by_slug(exported)] == [
        _comparable(item, ARTICLE_FIELDS) for item in _by_slug(expected)
    ]


def test_export_has_all_own_comments_including_hidden_and_edited(client, record_property):
    record_property("wi", "add-data-export#1.1")
    headers = _register(client)
    writer = _register(client, "veli")
    article = _article(client, writer, "velinin makalesi")
    url = f"/api/articles/{article['slug']}/comments"
    edited = _comment(client, headers, article["slug"], "ilk hali")
    response = client.put(f"{url}/{edited['id']}", headers=headers, json={"comment": {"body": "son hali"}})
    assert response.status_code == 200
    edited = response.json()["comment"]
    hidden = _comment(client, headers, article["slug"], "gizlenecek")
    response = client.post(f"{url}/{hidden['id']}/hide", headers=writer)
    assert response.status_code == 200
    hidden = response.json()["comment"]

    exported = sorted(_export(client, headers)["comments"], key=lambda item: item["id"])

    assert [_comparable(item, COMMENT_FIELDS) for item in exported] == [
        _comparable(item, COMMENT_FIELDS) for item in (edited, hidden)
    ]
    assert [item["article"] for item in exported] == [_ref(article)] * 2


def test_export_has_interactions(client, record_property):
    record_property("wi", "add-data-export#1.1")
    headers = _register(client)
    writer = _register(client, "veli")
    fan = _register(client, "ayse")
    other = _article(client, writer, "velinin makalesi")
    own = _article(client, headers, "alinin makalesi")
    _favorite(client, headers, other["slug"])
    _read(client, headers, other["slug"])
    _read(client, headers, other["slug"])
    _follow(client, headers, "veli")
    _follow(client, fan, "ali")
    _pin(client, headers, own["slug"])

    body = _export(client, headers)

    assert body["favorites"] == [_ref(other)]
    assert body["readArticles"] == [_ref(other)]
    assert body["following"] == ["veli"]
    assert body["followers"] == ["ayse"]
    assert body["pinnedArticle"] == _ref(own)


def test_export_has_notifications_of_every_type(client, record_property):
    record_property("wi", "add-data-export#1.1")
    headers = _register(client)
    writer = _register(client, "veli")
    own = _article(client, headers, "alinin makalesi")
    other = _article(client, writer, "velinin makalesi")
    _follow(client, writer, "ali")
    _favorite(client, writer, own["slug"])
    _comment(client, writer, own["slug"])
    _comment(client, writer, other["slug"], "bak @ali")
    listed = client.get("/api/notifications", headers=headers).json()["notifications"]

    exported = _export(client, headers)["notifications"]

    assert {item["type"] for item in exported} == {"follow", "favorite", "comment", "mention"}
    expected = [
        {
            "type": item["type"],
            "actor": "veli",
            "article": item["article"],
            "createdAt": _time(item["createdAt"]),
            "read": False,
        }
        for item in reversed(listed)
    ]
    fields = ("type", "actor", "article", "createdAt", "read")
    assert [_comparable(item, fields) for item in exported] == expected
    by_type = {item["type"]: item["article"] for item in exported}
    assert by_type == {"follow": None, "favorite": _ref(own), "comment": _ref(own), "mention": _ref(other)}


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, TOKEN_MISSING),
        ({"Authorization": "Bearer abc"}, TOKEN_MISSING),
        ({"Authorization": "Token abc.def.ghi"}, TOKEN_INVALID),
    ],
    ids=["no-header", "other-scheme", "bad-token"],
)
def test_export_requires_valid_token(client, record_property, headers, expected):
    record_property("wi", "add-data-export#1.1")

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 401
    assert response.json() == expected


def test_export_with_token_of_deleted_account_is_rejected(client, record_property):
    record_property("wi", "add-data-export#1.1")
    headers = _register(client)
    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})
    assert response.status_code == 204

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 401
    assert response.json() == TOKEN_INVALID


# 1.2: yalnızca token sahibinin verisi, sayfalama ve sıra


def test_export_does_not_contain_other_users_data(client, record_property):
    record_property("wi", "add-data-export#1.2")
    headers = _register(client)
    writer = _register(client, "veli")
    third = _register(client, "ayse")
    own = _article(client, headers, "alinin makalesi")
    other = _article(client, writer, "velinin makalesi", body="velinin gizli gövdesi")
    _article(client, writer, "velinin taslağı", draft=True)
    third_article = _article(client, third, "aysenin makalesi")
    _favorite(client, headers, other["slug"])
    _comment(client, writer, own["slug"], "velinin yorum metni")
    # `ali` ile ilgisi olmayan kayıtlar.
    _comment(client, third, other["slug"], "aysenin yorum metni")
    _favorite(client, writer, third_article["slug"])
    _read(client, writer, third_article["slug"])
    _follow(client, writer, "ayse")
    _follow(client, third, "veli")
    _pin(client, writer, other["slug"])

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 200
    for secret in (
        "veli@jake.jake",
        "velinin taslağı",
        "velinin gizli gövdesi",
        "velinin yorum metni",
        "aysenin",
    ):
        assert secret not in response.text
    body = response.json()
    assert [item["slug"] for item in body["articles"]] == [own["slug"]]
    assert body["comments"] == []
    assert body["favorites"] == [_ref(other)]
    assert body["readArticles"] == []
    assert body["following"] == []
    assert body["followers"] == []
    assert [(item["type"], item["actor"]) for item in body["notifications"]] == [("comment", "veli")]
    assert body["pinnedArticle"] is None


def test_export_lists_are_not_paginated(client, record_property):
    record_property("wi", "add-data-export#1.2")
    headers = _register(client)
    names, others = [], []
    for number in range(21):
        name = f"other{number:02}"
        other = _register(client, name)
        article = _article(client, other, f"öteki {number}")
        _article(client, headers, f"kendi {number}", draft=number % 2 == 0)
        _favorite(client, headers, article["slug"])
        _read(client, headers, article["slug"])
        _comment(client, headers, article["slug"])
        _follow(client, headers, name)
        _follow(client, other, "ali")
        names.append(name)
        others.append(_ref(article))

    body = _export(client, headers)

    assert len(body["articles"]) == 21
    assert len(body["comments"]) == 21
    assert len(body["notifications"]) == 21
    assert _by_slug(body["favorites"]) == _by_slug(others)
    assert _by_slug(body["readArticles"]) == _by_slug(others)
    assert sorted(body["following"]) == names
    assert sorted(body["followers"]) == names


def test_export_orders_articles_comments_and_notifications_oldest_first(client, session, record_property):
    record_property("wi", "add-data-export#1.2")
    headers = _register(client)
    writer = _register(client, "veli")
    other = _article(client, writer, "velinin makalesi")
    articles = [_article(client, headers, f"makale {number}") for number in range(3)]
    comments = [_comment(client, headers, other["slug"], f"yorum {number}") for number in range(3)]
    for article in articles:
        _favorite(client, writer, article["slug"])
    # Oluşturulma zamanları kayıt sırasının tersine çevrilir: sıra zamana göre olmalıdır.
    start = datetime(2020, 1, 1, tzinfo=UTC)
    ali = session.scalars(select(User.id).where(User.username == "ali")).one()
    for number in range(3):
        created = start - timedelta(days=number)
        session.execute(update(Article).where(Article.slug == articles[number]["slug"]).values(created_at=created))
        session.execute(update(Comment).where(Comment.id == comments[number]["id"]).values(created_at=created))
        session.execute(
            update(Notification)
            .where(Notification.recipient_id == ali, Notification.article.has(Article.slug == articles[number]["slug"]))
            .values(created_at=created)
        )
    session.commit()

    body = _export(client, headers)

    assert [item["title"] for item in body["articles"]] == ["makale 2", "makale 1", "makale 0"]
    assert [item["body"] for item in body["comments"]] == ["yorum 2", "yorum 1", "yorum 0"]
    assert [item["article"]["title"] for item in body["notifications"]] == ["makale 2", "makale 1", "makale 0"]


# 1.3: zamanı gelen taslak, okunmamış bildirim, okuma sayımı


def test_export_publishes_due_draft(client, session, record_property):
    record_property("wi", "add-data-export#1.3")
    headers = _register(client)
    slug = _article(client, headers, "zamanı gelen", publishAt=FUTURE)["slug"]
    due = datetime(2002, 1, 1, tzinfo=UTC)
    session.execute(update(Article).where(Article.slug == slug).values(publish_at=due))
    session.commit()

    [article] = _export(client, headers)["articles"]

    assert article["draft"] is False
    assert article["publishAt"] is None
    assert _time(article["createdAt"]) == due
    assert _time(article["updatedAt"]) == due
    stored = session.execute(select(Article.draft, Article.publish_at).where(Article.slug == slug)).one()
    assert tuple(stored) == (False, None)


def test_export_leaves_notifications_unread(client, record_property):
    record_property("wi", "add-data-export#1.3")
    headers = _register(client)
    writer = _register(client, "veli")
    own = _article(client, headers, "alinin makalesi")
    _comment(client, writer, own["slug"])

    first = _export(client, headers)
    second = _export(client, headers)

    assert [item["read"] for item in first["notifications"]] == [False]
    assert [item["read"] for item in second["notifications"]] == [False]
    assert client.get("/api/notifications", headers=headers).json()["unreadCount"] == 1


def test_export_does_not_count_as_a_read(client, record_property):
    record_property("wi", "add-data-export#1.3")
    headers = _register(client)
    writer = _register(client, "veli")
    other = _article(client, writer, "velinin makalesi")
    _favorite(client, headers, other["slug"])
    _comment(client, headers, other["slug"])

    _export(client, headers)

    assert _export(client, headers)["readArticles"] == []
    response = client.get(f"/api/articles/{other['slug']}/reads", headers=writer)
    assert response.json() == {"readCount": 0}


# 1.4: sorgu sayısı


def test_export_query_count_does_not_grow_with_records(client, connection, record_property):
    record_property("wi", "add-data-export#1.4")
    headers = _register(client)

    def add_records(number):
        """Her listeye, başka bir kullanıcıya ve makaleye bağlı birer kayıt ekler."""
        name = f"other{number}"
        other = _register(client, name)
        theirs = _article(client, other, f"öteki {number}")["slug"]
        own = _article(client, headers, f"kendi {number}", tagList=[name])["slug"]
        _favorite(client, headers, theirs)
        reaction = {"reaction": {"type": "funny"}}
        assert client.put(f"/api/articles/{theirs}/reactions", headers=headers, json=reaction).status_code == 200
        _read(client, headers, theirs)
        assert client.post(f"/api/articles/{theirs}/read-later", headers=headers).status_code == 200
        progress = client.put(f"/api/articles/{theirs}/progress", headers=headers, json={"progress": 40})
        assert progress.status_code == 204
        _comment(client, headers, theirs)
        highlight = {"highlight": {"text": "b", "occurrence": 0}}
        saved = client.post(f"/api/articles/{theirs}/highlights", headers=headers, json=highlight)
        assert saved.status_code == 201
        _follow(client, headers, name)
        _follow(client, other, "ali")
        group = client.post("/api/user/groups", headers=headers, json={"group": {"name": f"grup {number}"}})
        assert group.status_code == 201
        member = f"/api/user/groups/{group.json()['group']['id']}/authors/{name}"
        assert client.post(member, headers=headers).status_code == 200
        assert client.post(f"/api/profiles/{name}/mute", headers=headers).status_code == 200
        recommendation ={"recommendation": {"recipient": name}}
        sent = client.post(f"/api/articles/{theirs}/recommendations", headers=headers, json=recommendation)
        assert sent.status_code == 201
        _comment(client, other, own)
        _favorite(client, other, own)
        _pin(client, headers, own)
        # Biri kendi, biri başkasının anketi; `headers` yalnızca ikincisine oy verir.
        poll = {"poll": {"question": "soru", "options": ["a", "b"]}}
        assert client.put(f"/api/articles/{own}/poll", headers=headers, json=poll).status_code == 200
        created = client.put(f"/api/articles/{theirs}/poll", headers=other, json=poll)
        assert created.status_code == 200
        vote = {"vote": {"optionId": created.json()["poll"]["options"][0]["id"]}}
        assert client.post(f"/api/articles/{theirs}/poll/vote", headers=headers, json=vote).status_code == 200
        response = client.post("/api/user/lists", headers=headers, json={"list": {"name": f"liste {number}"}})
        assert response.status_code == 201
        path = f"/api/user/lists/{response.json()['list']['id']}/articles/{theirs}"
        assert client.post(path, headers=headers).status_code == 200
        # Engel takipleri kaldırdığı için engellenen ayrı bir kullanıcıdır.
        _register(client, f"blocked{number}")
        _block(client, headers, f"blocked{number}")
        announcement = {"announcement": {"body": f"duyuru {number}"}}
        assert client.post("/api/announcements", headers=headers, json=announcement).status_code == 201
        # Liste her turda yenisiyle değiştirilir; en çok 5 adres kaydedilebilir.
        links = [{"name": f"adres {i}", "url": f"https://example.com/{i}"} for i in range(min(number + 1, 5))]
        assert client.put("/api/user", headers=headers, json={"user": {"links": links}}).status_code == 200
        search = {"savedSearch": {"name": f"arama {number}", "q": "golang"}}
        assert client.post("/api/user/saved-searches", headers=headers, json=search).status_code == 201
        # 24 saatlik sınır: sonraki turda yeniden duyuru yayımlanabilsin.
        _age(connection, timedelta(hours=25))

    def measure():
        statements = []

        def count(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            body = _export(client, headers)
        finally:
            event.remove(connection, "before_cursor_execute", count)
        return len(statements), {name: len(body[name]) for name in LISTS}

    for number in range(2):
        add_records(number)
    few_count, few = measure()
    for number in range(2, 7):
        add_records(number)

    many_count, many = measure()

    assert few == {**dict.fromkeys(LISTS, 2), "notifications": 6}
    assert many == {**dict.fromkeys(LISTS, 7), "notifications": 21, "links": 5}
    assert many_count <= few_count


# 1.7: engellenen kullanıcılar


def test_export_has_every_blocked_username_sorted_without_blockers(client, record_property):
    record_property("wi", "add-data-export#1.7")
    headers = _register(client)
    blocker = _register(client, "ayse")
    names = [f"veli{number:02}" for number in range(21)]
    # Kayıt ve engelleme sırası username sırasından farklıdır.
    for number in range(21):
        _register(client, names[number * 8 % 21])
    for number in range(21):
        _block(client, headers, names[number * 5 % 21])
    _block(client, blocker, "ali")

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 200
    assert response.json()["blockedUsers"] == names
    assert "ayse" not in response.text


# 1.8: yorumlarda `parentId`


def test_export_comments_have_parent_id(client, record_property):
    record_property("wi", "add-data-export#1.8")
    headers = _register(client)
    writer = _register(client, "veli")
    slug = _article(client, writer, "velinin makalesi")["slug"]
    url = f"/api/articles/{slug}/comments"

    def reply(comment_id, body):
        response = client.post(f"{url}/{comment_id}/replies", headers=headers, json={"comment": {"body": body}})
        assert response.status_code == 201
        return response.json()["comment"]

    top = _comment(client, headers, slug, "ilk yorum")
    own_reply = reply(top["id"], "kendi yorumuna cevap")
    theirs = _comment(client, writer, slug, "velinin yorumu")
    other_reply = reply(theirs["id"], "veliye cevap")
    assert client.post(f"{url}/{top['id']}/hide", headers=writer).status_code == 200

    exported = _export(client, headers)["comments"]

    assert {item["id"]: item["parentId"] for item in exported} == {
        top["id"]: None,
        own_reply["id"]: top["id"],
        other_reply["id"]: theirs["id"],
    }
