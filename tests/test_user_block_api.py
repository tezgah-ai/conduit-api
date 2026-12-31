"""Kullanıcı engelleme: `POST`/`DELETE /api/profiles/{username}/block` ve engelin etkileri."""
import secrets

import pytest

PROFILE_NOT_FOUND = {"errors": {"profile": ["not found"]}}
FOLLOW_BLOCKED = {"errors": {"profile": ["blocked"]}}
COMMENTS_BLOCKED = {"errors": {"comments": ["blocked"]}}
COMMENT_BLOCKED = {"errors": {"comment": ["blocked"]}}
BODIES = pytest.mark.parametrize(
    "content",
    [
        b'{"comment": {"body": "x"}}',
        b'{"comment": {"body": ""}}',
        b'{"comment": {"body": 5}}',
        b'{"comment": {}}',
        b"",
    ],
    ids=["valid", "empty", "number", "missing", "no-payload"],
)


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    # E-posta username'den üretilmez: username `/` içerebilir.
    user = {"username": username, "email": f"b{secrets.token_hex(8)}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _users(client, *names):
    return {name: _register(client, name) for name in names}


def _expected(username, blocking, following=False, followers_count=0):
    return {
        "username": username,
        "bio": None,
        "image": None,
        "following": following,
        "followersCount": followers_count,
        "blocking": blocking,
        # Bu dosyada kimse sessize alınmaz.
        "muted": False,
        # Bu dosyada `_expected` ile karşılaştırılan isteklerde ortak takipçi oluşmaz.
        "commonFollowers": {"count": 0, "usernames": []},
        "links": [],
        "acceptsQuestions": True,
    }


def _profile(response):
    assert response.status_code == 200
    return response.json()["profile"]


def _read(client, username, headers=None):
    return _profile(client.get(f"/api/profiles/{username}", headers=headers or {}))


def _block(client, username, headers):
    return _profile(client.post(f"/api/profiles/{username}/block", headers=headers))


def _unblock(client, username, headers):
    return _profile(client.delete(f"/api/profiles/{username}/block", headers=headers))


def _follow(client, username, headers):
    return client.post(f"/api/profiles/{username}/follow", headers=headers)


def _article(client, headers, **changes):
    article = {"title": "How to train your dragon", "description": "d", "body": "b", **changes}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _post_comment(client, slug, headers, body="It takes a Jacobian"):
    return client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})


def _comment(client, slug, headers, body="It takes a Jacobian"):
    response = _post_comment(client, slug, headers, body)
    assert response.status_code == 201
    return response.json()["comment"]


def _comments(client, slug, headers=None):
    response = client.get(f"/api/articles/{slug}/comments", headers=headers or {})
    assert response.status_code == 200
    return response.json()["comments"]


def _notifications(client, headers):
    """`(tür, eylemi yapan)` çiftleri, sıralı."""
    response = client.get("/api/notifications", headers=headers)
    assert response.status_code == 200
    found = response.json()["notifications"]
    assert response.json()["notificationsCount"] == len(found)
    return sorted((item["type"], item["actor"]["username"]) for item in found)


# 1.2: endpoint'ler ve `blocking` alanı


def test_block_and_unblock_are_repeatable_and_return_profile(client, record_property):
    record_property("wi", "add-user-blocking#1.2")
    users = _users(client, "ali", "veli")
    ali = users["ali"]

    assert _unblock(client, "veli", ali) == _expected("veli", False)
    for _ in range(2):
        assert _block(client, "veli", ali) == _expected("veli", True)
        assert _read(client, "veli", ali) == _expected("veli", True)
    for _ in range(2):
        assert _unblock(client, "veli", ali) == _expected("veli", False)
        assert _read(client, "veli", ali) == _expected("veli", False)


def test_blocking_is_true_only_for_the_blocker(client, record_property):
    record_property("wi", "add-user-blocking#1.2")
    users = _users(client, "ali", "veli", "other")
    _block(client, "veli", users["ali"])

    bad_token = {"Authorization": "Token abc.def.ghi"}
    for headers in ({}, bad_token, users["veli"], users["other"]):
        assert _read(client, "veli", headers) == _expected("veli", False)
    assert _read(client, "ali", users["veli"]) == _expected("ali", False)
    assert _read(client, "other", users["ali"]) == _expected("other", False)


def test_blocking_oneself_is_not_recorded(client, connection, record_property):
    record_property("wi", "add-user-blocking#1.2")
    ali = _register(client, "ali")

    assert _block(client, "ali", ali) == _expected("ali", False)
    assert _read(client, "ali", ali) == _expected("ali", False)
    assert _unblock(client, "ali", ali) == _expected("ali", False)
    from conduit.models.block import Block

    assert connection.execute(Block.__table__.select()).all() == []


@pytest.mark.parametrize(
    ("headers", "message"),
    [({}, "is missing"), ({"Authorization": "Token abc.def.ghi"}, "is invalid")],
    ids=["no-header", "bad-token"],
)
@pytest.mark.parametrize("username", ["veli", "nobody-here"], ids=["existing", "missing"])
@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_block_requests_check_identity_first(client, record_property, method, username, headers, message):
    record_property("wi", "add-user-blocking#1.2")
    _register(client, "veli")

    response = client.request(method, f"/api/profiles/{username}/block", headers=headers)

    assert response.status_code == 401
    assert response.json() == {"errors": {"token": [message]}}


@pytest.mark.parametrize("method", ["POST", "DELETE"])
def test_block_requests_for_missing_user_return_not_found(client, record_property, method):
    record_property("wi", "add-user-blocking#1.2")
    ali = _register(client, "ali")

    response = client.request(method, "/api/profiles/nobody-here/block", headers=ali)

    assert response.status_code == 404
    assert response.json() == PROFILE_NOT_FOUND


def test_username_with_slash_can_be_blocked_and_unblocked(client, record_property):
    record_property("wi", "add-user-blocking#1.2")
    users = _users(client, "ali", "ve/li")
    ali = users["ali"]

    assert _block(client, "ve/li", ali) == _expected("ve/li", True)
    assert _read(client, "ve/li", ali) == _expected("ve/li", True)
    assert _unblock(client, "ve/li", ali) == _expected("ve/li", False)


def test_author_objects_have_no_blocking_field(client, record_property):
    record_property("wi", "add-user-blocking#1.2")
    users = _users(client, "ali", "veli")
    slug = _article(client, users["veli"])
    _comment(client, slug, users["veli"])
    _block(client, "veli", users["ali"])

    read = client.get(f"/api/articles/{slug}", headers=users["ali"])
    comments = _comments(client, slug, users["ali"])

    author = {"username": "veli", "bio": None, "image": None, "following": False}
    assert read.json()["article"]["author"] == author
    assert [item["author"] for item in comments] == [author]


# 1.3: takipler


def test_block_removes_follows_and_follow_notifications_in_both_directions(client, record_property):
    record_property("wi", "add-user-blocking#1.3")
    users = _users(client, "ali", "veli", "other")
    ali, veli, other = users["ali"], users["veli"], users["other"]
    slug = _article(client, ali)
    for username, headers in (("veli", ali), ("ali", veli), ("ali", other), ("veli", other), ("other", ali)):
        assert _follow(client, username, headers).status_code == 200
    _comment(client, slug, veli)

    blocked = _block(client, "veli", ali)

    assert blocked == _expected("veli", True, followers_count=1)
    assert _read(client, "ali", veli) == _expected("ali", False, followers_count=1)
    assert _read(client, "veli", other) == _expected("veli", False, following=True, followers_count=1)
    assert _read(client, "other", ali) == _expected("other", False, following=True, followers_count=1)
    # Takip dışındaki bildirimler ve başkalarının takip bildirimleri kalır.
    assert _notifications(client, ali) == [("comment", "veli"), ("follow", "other")]
    assert _notifications(client, veli) == [("follow", "other")]


@pytest.mark.parametrize("requester", ["blocker", "blocked"])
def test_follow_is_rejected_while_blocked(client, record_property, requester):
    record_property("wi", "add-user-blocking#1.3")
    users = _users(client, "blocker", "blocked")
    target = "blocked" if requester == "blocker" else "blocker"
    _block(client, "blocked", users["blocker"])

    response = _follow(client, target, users[requester])

    assert response.status_code == 403
    assert response.json() == FOLLOW_BLOCKED
    assert _read(client, target)["followersCount"] == 0
    assert _notifications(client, users[target]) == []
    # Takibi bırakma isteği reddedilmez.
    unfollowed = _profile(client.delete(f"/api/profiles/{target}/follow", headers=users[requester]))
    assert unfollowed == _expected(target, requester == "blocker")


def test_unblock_does_not_restore_follows_and_allows_following_again(client, record_property):
    record_property("wi", "add-user-blocking#1.3")
    users = _users(client, "ali", "veli")
    ali, veli = users["ali"], users["veli"]
    assert _follow(client, "ali", veli).status_code == 200
    assert _follow(client, "veli", ali).status_code == 200
    _block(client, "veli", ali)

    _unblock(client, "veli", ali)

    assert _read(client, "ali", veli) == _expected("ali", False)
    assert _read(client, "veli", ali) == _expected("veli", False)
    assert _profile(_follow(client, "ali", veli)) == _expected("ali", False, following=True, followers_count=1)
    assert _profile(_follow(client, "veli", ali)) == _expected("veli", False, following=True, followers_count=1)


def test_follow_stays_rejected_until_both_blocks_are_removed(client, record_property):
    record_property("wi", "add-user-blocking#1.3")
    users = _users(client, "ali", "veli")
    ali, veli = users["ali"], users["veli"]
    _block(client, "veli", ali)
    _block(client, "ali", veli)

    _unblock(client, "veli", ali)

    assert _follow(client, "veli", ali).status_code == 403
    assert _follow(client, "ali", veli).status_code == 403
    _unblock(client, "ali", veli)
    assert _follow(client, "veli", ali).status_code == 200
    assert _follow(client, "ali", veli).status_code == 200


# 1.5: yorum ekleme ve düzenleme


@BODIES
def test_blocked_user_cannot_comment_before_body_validation(client, record_property, content):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli")
    slug = _article(client, users["ali"])
    _block(client, "veli", users["ali"])

    response = client.post(
        f"/api/articles/{slug}/comments",
        headers={**users["veli"], "Content-Type": "application/json"},
        content=content,
    )

    assert response.status_code == 403
    assert response.json() == COMMENTS_BLOCKED
    assert _comments(client, slug, users["ali"]) == []
    assert _notifications(client, users["ali"]) == []


def test_block_only_stops_comments_of_blocked_user_on_blockers_articles(client, record_property):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli", "other")
    ali, veli, other = users["ali"], users["veli"], users["other"]
    own, theirs, third = (_article(client, headers) for headers in (ali, veli, other))
    _block(client, "veli", ali)

    assert _post_comment(client, third, veli).status_code == 201
    assert _post_comment(client, theirs, ali).status_code == 201
    assert _post_comment(client, own, other).status_code == 201
    assert _post_comment(client, own, veli).status_code == 403

    _unblock(client, "veli", ali)

    assert _post_comment(client, own, veli).status_code == 201


def test_closed_article_is_reported_before_block(client, record_property):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli")
    slug = _article(client, users["ali"])
    _block(client, "veli", users["ali"])
    assert client.post(f"/api/articles/{slug}/comment-lock", headers=users["ali"]).status_code == 200

    response = _post_comment(client, slug, users["veli"], body="")

    assert response.status_code == 403
    assert response.json() == {"errors": {"comments": ["closed"]}}


@pytest.mark.parametrize("draft", [None, True], ids=["missing", "draft"])
def test_unpublished_article_is_reported_before_block(client, record_property, draft):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli")
    slug = "no-such-article" if draft is None else _article(client, users["ali"], draft=draft)
    _block(client, "veli", users["ali"])

    response = _post_comment(client, slug, users["veli"], body="")

    assert response.status_code == 404
    assert response.json() == {"errors": {"article": ["not found"]}}


@BODIES
@pytest.mark.parametrize("closed", [False, True], ids=["open", "closed"])
def test_blocked_user_cannot_edit_old_comment_before_body_validation(client, record_property, closed, content):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli")
    slug = _article(client, users["ali"])
    comment = _comment(client, slug, users["veli"])
    _block(client, "veli", users["ali"])
    if closed:
        assert client.post(f"/api/articles/{slug}/comment-lock", headers=users["ali"]).status_code == 200

    response = client.put(
        f"/api/articles/{slug}/comments/{comment['id']}",
        headers={**users["veli"], "Content-Type": "application/json"},
        content=content,
    )

    assert response.status_code == 403
    assert response.json() == COMMENT_BLOCKED
    assert _comments(client, slug) == [comment]


def test_comment_edit_checks_existence_and_ownership_before_block(client, record_property):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli")
    slug = _article(client, users["ali"])
    foreign = _comment(client, slug, users["ali"])
    _block(client, "veli", users["ali"])
    body = {"comment": {"body": ""}}

    missing = client.put(f"/api/articles/{slug}/comments/999999999", headers=users["veli"], json=body)
    not_owner = client.put(f"/api/articles/{slug}/comments/{foreign['id']}", headers=users["veli"], json=body)

    assert missing.status_code == 404
    assert missing.json() == {"errors": {"comment": ["not found"]}}
    assert not_owner.status_code == 403
    assert not_owner.json() == {"errors": {"comment": ["forbidden"]}}


def test_old_comment_stays_and_can_be_deleted_by_blocked_owner(client, record_property):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli")
    slug = _article(client, users["ali"])
    comment = _comment(client, slug, users["veli"])
    _block(client, "veli", users["ali"])

    assert _comments(client, slug) == [comment]
    deleted = client.delete(f"/api/articles/{slug}/comments/{comment['id']}", headers=users["veli"])
    assert deleted.status_code == 204
    assert _comments(client, slug) == []


def test_edit_is_allowed_elsewhere_and_after_unblock(client, record_property):
    record_property("wi", "add-user-blocking#1.5")
    users = _users(client, "ali", "veli", "other")
    own = _article(client, users["ali"])
    third = _article(client, users["other"])
    on_own = _comment(client, own, users["veli"])
    on_third = _comment(client, third, users["veli"])
    _block(client, "veli", users["ali"])
    body = {"comment": {"body": "yeni"}}

    elsewhere = client.put(f"/api/articles/{third}/comments/{on_third['id']}", headers=users["veli"], json=body)
    _unblock(client, "veli", users["ali"])
    after = client.put(f"/api/articles/{own}/comments/{on_own['id']}", headers=users["veli"], json=body)

    assert elsewhere.status_code == 200
    assert after.status_code == 200


# 1.6: favori ve etiket bildirimleri


def test_favorite_of_blocked_user_succeeds_without_notification(client, record_property):
    record_property("wi", "add-user-blocking#1.6")
    users = _users(client, "ali", "veli", "other")
    ali = users["ali"]
    slug = _article(client, ali)
    _block(client, "veli", ali)

    response = client.post(f"/api/articles/{slug}/favorite", headers=users["veli"])
    assert client.post(f"/api/articles/{slug}/favorite", headers=users["other"]).status_code == 200

    assert response.status_code == 200
    assert response.json()["article"]["favorited"] is True
    assert _notifications(client, ali) == [("favorite", "other")]


def test_notifications_created_before_block_are_kept(client, record_property):
    record_property("wi", "add-user-blocking#1.6")
    users = _users(client, "ali", "veli")
    ali = users["ali"]
    slug = _article(client, ali)
    _comment(client, slug, users["veli"])
    assert client.post(f"/api/articles/{slug}/favorite", headers=users["veli"]).status_code == 200

    _block(client, "veli", ali)

    assert _notifications(client, ali) == [("comment", "veli"), ("favorite", "veli")]


def test_mention_by_blocked_user_skips_only_the_blocker(client, record_property):
    record_property("wi", "add-user-blocking#1.6")
    users = _users(client, "ali", "veli", "ayse", "other")
    slug = _article(client, users["other"])
    _block(client, "veli", users["ali"])

    _comment(client, slug, users["veli"], body="@ALI ve @ayse")

    assert _notifications(client, users["ali"]) == []
    assert _notifications(client, users["ayse"]) == [("mention", "veli")]
    assert _notifications(client, users["other"]) == [("comment", "veli")]


def test_blocker_mentioning_blocked_user_still_notifies(client, record_property):
    record_property("wi", "add-user-blocking#1.6")
    users = _users(client, "ali", "veli", "other")
    slug = _article(client, users["other"])
    _block(client, "veli", users["ali"])

    _comment(client, slug, users["ali"], body="@veli")

    assert _notifications(client, users["veli"]) == [("mention", "ali")]


def test_skipped_blockers_do_not_count_toward_mention_limit(client, record_property):
    record_property("wi", "add-user-blocking#1.6")
    users = _users(client, "veli", "other", "blocker-a", "blocker-b")
    names = [f"reader{n:02d}" for n in range(10)]
    users.update(_users(client, *names))
    slug = _article(client, users["other"])
    for blocker in ("blocker-a", "blocker-b"):
        _block(client, "veli", users[blocker])

    body = " ".join(f"@{name}" for name in ["blocker-a", "blocker-b", *names])
    _comment(client, slug, users["veli"], body=body)

    assert _notifications(client, users["blocker-a"]) == []
    assert _notifications(client, users["blocker-b"]) == []
    for name in names:
        assert _notifications(client, users[name]) == [("mention", "veli")]
