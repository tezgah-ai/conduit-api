"""Makalenin eski sürümleri: saklama, listeleme, okuma, geri dönme, dışa aktarma ve kalıcı silme."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from conduit.models.article import Article, ArticleSlug

PASSWORD = "jakejake"
FUTURE = "2099-01-15T12:30:00Z"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
VERSION_NOT_FOUND = {"errors": {"version": ["not found"]}}
FORBIDDEN = {"errors": {"article": ["forbidden"]}}
TOKEN_MISSING = {"errors": {"token": ["is missing"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
EMPTY = {"versions": [], "versionsCount": 0}
CONTENT = ("title", "description", "body", "tagList")
# Sayı olmayan, çok büyük ya da hiçbir sürüme ait olmayan `id` değerleri.
BAD_IDS = ["abc", "1.5", "-1", "0", "²", "999999999", "9223372036854775808", "999999999999999999999"]


def _register(client, username="yazar"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _create(client, headers, title="Makale", **fields):
    article = {"title": title, "description": "d", "body": "b", **fields}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]


def _update(client, headers, slug, **fields):
    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": fields})
    assert response.status_code == 200
    return response.json()["article"]


def _get(client, path, headers=None):
    response = client.get(path, headers=headers or {})
    assert response.status_code == 200
    return response.json()


def _read(client, headers, slug):
    return _get(client, f"/api/articles/{slug}", headers)["article"]


def _versions(client, headers, slug):
    return _get(client, f"/api/articles/{slug}/versions", headers)


def _version(client, headers, slug, version_id):
    return _get(client, f"/api/articles/{slug}/versions/{version_id}", headers)["version"]


def _restore(client, headers, slug, version_id):
    return client.post(f"/api/articles/{slug}/versions/{version_id}/restore", headers=headers)


def _restored(client, headers, slug, version_id):
    response = _restore(client, headers, slug, version_id)
    assert response.status_code == 200
    return response.json()["article"]


def _updated_once(client, headers, title="Makale", **fields):
    """Gövdesi bir kez değiştirilmiş makale ve sürümünün `id`si."""
    created = _create(client, headers, title, **fields)
    article = _update(client, headers, created["slug"], body="yeni gövde")
    [version] = _versions(client, headers, article["slug"])["versions"]
    return article, version["id"]


# 1.2: güncellemede önceki hâlin saklanması


@pytest.mark.parametrize(
    "change",
    [
        {"title": "Yeni başlık"},
        {"description": "yeni açıklama"},
        {"body": "yeni gövde"},
        {"tagList": ["a", "c"]},
        {"tagList": ["b", "a"]},
        {"tagList": []},
    ],
    ids=["title", "description", "body", "tag", "tag-order", "no-tags"],
)
def test_changing_content_saves_previous_values(client, record_property, change):
    record_property("wi", "add-article-versions#1.2")
    headers = _register(client)
    before = _create(client, headers, "Eski başlık", description="açıklama", body="gövde", tagList=["a", "b"])

    after = _update(client, headers, before["slug"], **change)

    body = _versions(client, headers, after["slug"])
    assert body["versionsCount"] == 1
    [item] = body["versions"]
    assert type(item["id"]) is int
    assert item["savedAt"] == before["updatedAt"]
    assert item["title"] == before["title"]
    version = _version(client, headers, after["slug"], item["id"])
    assert {name: version[name] for name in CONTENT} == {name: before[name] for name in CONTENT}


def test_every_change_adds_a_version_newest_first(client, record_property):
    record_property("wi", "add-article-versions#1.2")
    headers = _register(client)
    first = _create(client, headers, "Bir")
    second = _update(client, headers, first["slug"], title="İki")
    third = _update(client, headers, second["slug"], title="Üç")

    body = _versions(client, headers, third["slug"])

    assert body["versionsCount"] == 2
    assert [(item["title"], item["savedAt"]) for item in body["versions"]] == [
        ("İki", second["updatedAt"]),
        ("Bir", first["updatedAt"]),
    ]


@pytest.mark.parametrize("draft", [True, False], ids=["draft", "published"])
def test_update_without_content_change_saves_nothing(client, record_property, draft):
    record_property("wi", "add-article-versions#1.2")
    headers = _register(client)
    article = _create(client, headers, tagList=["a", "b"], draft=draft)
    slug = article["slug"]

    _update(client, headers, slug, **{name: article[name] for name in CONTENT})
    _update(client, headers, slug, tagList=["a", "a", "b"])
    _update(client, headers, slug, series="Dersler")
    client.put(f"/api/articles/{slug}", headers=headers, json={"article": {}})
    if draft:
        _update(client, headers, slug, publishAt=FUTURE)
        _update(client, headers, slug, draft=False)

    assert _versions(client, headers, slug) == EMPTY


@pytest.mark.parametrize(
    "fields",
    [{"body": "yeni", "title": ""}, {"body": "yeni", "tagList": "a"}, {"body": "yeni", "draft": True}],
    ids=["blank-title", "bad-tags", "unpublish"],
)
def test_rejected_update_saves_nothing(client, record_property, fields):
    record_property("wi", "add-article-versions#1.2")
    headers = _register(client)
    slug = _create(client, headers)["slug"]

    response = client.put(f"/api/articles/{slug}", headers=headers, json={"article": fields})

    assert response.status_code == 422
    assert _versions(client, headers, slug) == EMPTY


def test_draft_content_change_is_saved(client, record_property):
    record_property("wi", "add-article-versions#1.2")
    headers = _register(client)
    slug = _create(client, headers, draft=True)["slug"]

    _update(client, headers, slug, body="yeni gövde")

    assert _versions(client, headers, slug)["versionsCount"] == 1


# 1.3: sürüm listesi ve okuma


def test_version_has_all_saved_values(client, record_property):
    record_property("wi", "add-article-versions#1.3")
    headers = _register(client)
    before = _create(client, headers, "Eski", description="eski açıklama", body="eski gövde", tagList=["a", "b"])
    after = _update(
        client, headers, before["slug"], title="Yeni", description="yeni", body="yeni gövde", tagList=["c"]
    )
    [item] = _versions(client, headers, after["slug"])["versions"]

    version = _version(client, headers, after["slug"], item["id"])

    assert version == {
        "id": item["id"],
        "savedAt": before["updatedAt"],
        "title": "Eski",
        "description": "eski açıklama",
        "body": "eski gövde",
        "tagList": ["a", "b"],
    }


def test_version_of_another_article_is_not_found(client, record_property):
    record_property("wi", "add-article-versions#1.3")
    headers = _register(client)
    first, _ = _updated_once(client, headers, "Birinci")
    _, other_id = _updated_once(client, headers, "İkinci")

    response = client.get(f"/api/articles/{first['slug']}/versions/{other_id}", headers=headers)

    assert response.status_code == 404
    assert response.json() == VERSION_NOT_FOUND


@pytest.mark.parametrize("version_id", BAD_IDS)
def test_unknown_version_id_is_not_found(client, record_property, version_id):
    record_property("wi", "add-article-versions#1.3")
    headers = _register(client)
    article, _ = _updated_once(client, headers)

    response = client.get(f"/api/articles/{article['slug']}/versions/{version_id}", headers=headers)

    assert response.status_code == 404
    assert response.json() == VERSION_NOT_FOUND


def _version_requests(client, slug, version_id, headers):
    base = f"/api/articles/{slug}/versions"
    return [
        client.get(base, headers=headers),
        client.get(f"{base}/{version_id}", headers=headers),
        client.post(f"{base}/{version_id}/restore", headers=headers),
    ]


@pytest.mark.parametrize(
    ("headers", "expected"),
    [({}, TOKEN_MISSING), ({"Authorization": "Token abc.def.ghi"}, TOKEN_INVALID)],
    ids=["no-header", "bad-token"],
)
def test_version_endpoints_require_valid_token(client, record_property, headers, expected):
    record_property("wi", "add-article-versions#1.3")
    writer = _register(client)
    article, version_id = _updated_once(client, writer)

    for slug in (article["slug"], "olmayan-makale"):
        for response in _version_requests(client, slug, version_id, headers):
            assert response.status_code == 401
            assert response.json() == expected

    assert _read(client, writer, article["slug"]) == article


def test_version_endpoints_are_forbidden_to_others(client, record_property):
    record_property("wi", "add-article-versions#1.3")
    writer, other = _register(client), _register(client, "okur")
    article, version_id = _updated_once(client, writer)

    for response in _version_requests(client, article["slug"], version_id, other):
        assert response.status_code == 403
        assert response.json() == FORBIDDEN

    assert _read(client, writer, article["slug"]) == article
    assert _versions(client, writer, article["slug"])["versionsCount"] == 1


def test_version_endpoints_hide_others_draft_and_missing_article(client, record_property):
    record_property("wi", "add-article-versions#1.3")
    writer, other = _register(client), _register(client, "okur")
    draft, version_id = _updated_once(client, writer, draft=True)

    for slug in (draft["slug"], "olmayan-makale"):
        for response in _version_requests(client, slug, version_id, other):
            assert response.status_code == 404
            assert response.json() == ARTICLE_NOT_FOUND

    assert _read(client, writer, draft["slug"]) == draft


def test_trashed_article_hides_versions_until_restored(client, record_property):
    record_property("wi", "add-article-versions#1.3")
    headers = _register(client)
    article, version_id = _updated_once(client, headers)
    slug = article["slug"]
    before = _versions(client, headers, slug)
    assert client.delete(f"/api/articles/{slug}", headers=headers).status_code == 204

    for response in _version_requests(client, slug, version_id, headers):
        assert response.status_code == 404
        assert response.json() == ARTICLE_NOT_FOUND

    assert client.post(f"/api/user/deleted-articles/{slug}/restore", headers=headers).status_code == 200
    assert _versions(client, headers, slug) == before


# 1.4: eski sürüme dönme


def test_restore_applies_version_and_saves_current_one(client, record_property):
    record_property("wi", "add-article-versions#1.4")
    headers = _register(client)
    first = _create(client, headers, "İlk başlık", description="ilk", body="birinci", tagList=["a", "b"])
    second = _update(
        client, headers, first["slug"], title="Son başlık", description="son", body="ikinci", tagList=["c"]
    )
    [item] = _versions(client, headers, second["slug"])["versions"]

    article = _restored(client, headers, second["slug"], item["id"])

    assert {name: article[name] for name in CONTENT} == {name: first[name] for name in CONTENT}
    assert article["slug"] == first["slug"]
    assert article["createdAt"] == first["createdAt"]
    assert datetime.fromisoformat(article["updatedAt"]) > datetime.fromisoformat(second["updatedAt"])
    assert article == _read(client, headers, article["slug"])
    assert _read(client, headers, second["slug"]) == article
    body = _versions(client, headers, article["slug"])
    assert body["versionsCount"] == 2
    newest = _version(client, headers, article["slug"], body["versions"][0]["id"])
    assert newest["savedAt"] == second["updatedAt"]
    assert {name: newest[name] for name in CONTENT} == {name: second[name] for name in CONTENT}


def test_restore_keeps_publication_series_and_comment_lock(client, record_property):
    record_property("wi", "add-article-versions#1.4")
    headers = _register(client)
    slug = _create(client, headers, body="eski", draft=True)["slug"]
    _update(client, headers, slug, body="yeni")
    _update(client, headers, slug, draft=False)
    _update(client, headers, slug, series="Dersler")
    assert client.post(f"/api/articles/{slug}/comment-lock", headers=headers).status_code == 200
    before = _read(client, headers, slug)
    [item] = _versions(client, headers, slug)["versions"]

    article = _restored(client, headers, slug, item["id"])

    assert article["body"] == "eski"
    for name in ("draft", "publishAt", "series", "commentsClosed", "createdAt"):
        assert article[name] == before[name]


def test_restore_keeps_schedule_of_draft(client, record_property):
    record_property("wi", "add-article-versions#1.4")
    headers = _register(client)
    article, version_id = _updated_once(client, headers, publishAt=FUTURE)

    restored = _restored(client, headers, article["slug"], version_id)

    assert restored["body"] == "b"
    assert restored["draft"] is True
    assert restored["publishAt"] == article["publishAt"]


def test_restoring_same_content_changes_nothing(client, record_property):
    record_property("wi", "add-article-versions#1.4")
    headers = _register(client)
    article, version_id = _updated_once(client, headers)
    first = _restored(client, headers, article["slug"], version_id)
    versions = _versions(client, headers, article["slug"])

    second = _restored(client, headers, article["slug"], version_id)

    assert second == first
    assert _versions(client, headers, article["slug"]) == versions


@pytest.mark.parametrize("version_id", BAD_IDS)
def test_restoring_unknown_version_id_is_not_found(client, record_property, version_id):
    record_property("wi", "add-article-versions#1.4")
    headers = _register(client)
    article, _ = _updated_once(client, headers)

    response = _restore(client, headers, article["slug"], version_id)

    assert response.status_code == 404
    assert response.json() == VERSION_NOT_FOUND
    assert _read(client, headers, article["slug"]) == article


def test_restoring_version_of_another_article_is_not_found(client, record_property):
    record_property("wi", "add-article-versions#1.4")
    headers = _register(client)
    first, _ = _updated_once(client, headers, "Birinci")
    _, other_id = _updated_once(client, headers, "İkinci")

    response = _restore(client, headers, first["slug"], other_id)

    assert response.status_code == 404
    assert response.json() == VERSION_NOT_FOUND
    assert _read(client, headers, first["slug"]) == first
    assert _versions(client, headers, first["slug"])["versionsCount"] == 1


# 1.5: dışa aktarma


def test_export_has_versions_of_each_article_newest_first(client, record_property):
    record_property("wi", "add-article-versions#1.5")
    headers, other = _register(client), _register(client, "okur")
    first = _create(client, headers, "Değişen", description="açıklama", body="birinci", tagList=["z", "a"])
    second = _update(client, headers, first["slug"], body="ikinci")
    third = _update(client, headers, first["slug"], body="üçüncü")
    untouched = _create(client, headers, "Değişmeyen")
    _updated_once(client, other, "Başkasının", body="başkasının eski gövdesi")

    response = client.get("/api/user/export", headers=headers)

    assert response.status_code == 200
    assert "başkasının eski gövdesi" not in response.text
    versions = {item["slug"]: item["versions"] for item in response.json()["articles"]}
    expected = [
        {
            "savedAt": old["updatedAt"],
            "title": "Değişen",
            "description": "açıklama",
            "body": old["body"],
            "tagList": ["z", "a"],
        }
        for old in (second, first)
    ]
    assert third["body"] == "üçüncü"
    assert versions == {first["slug"]: expected, untouched["slug"]: []}


# 1.6: kalıcı silme


def _article_id(session, slug):
    return session.execute(select(ArticleSlug.article_id).where(ArticleSlug.slug == slug)).scalar_one()


def _version_rows(session, article_id):
    from conduit.models.article_version import ArticleVersion

    query = select(func.count()).select_from(ArticleVersion).where(ArticleVersion.article_id == article_id)
    return session.execute(query).scalar_one()


def _trashed_with_version(client, session, headers):
    """Bir sürümü olan, silinen yazılara taşınmış makalenin `slug` ve `id` değerleri."""
    article, _ = _updated_once(client, headers)
    article_id = _article_id(session, article["slug"])
    assert client.delete(f"/api/articles/{article['slug']}", headers=headers).status_code == 204
    # Geçici silmede sürüm kalır.
    assert _version_rows(session, article_id) == 1
    return article["slug"], article_id


def test_manual_purge_deletes_versions(client, session, record_property):
    record_property("wi", "add-article-versions#1.6")
    headers = _register(client)
    slug, article_id = _trashed_with_version(client, session, headers)

    assert client.delete(f"/api/user/deleted-articles/{slug}", headers=headers).status_code == 204

    assert _version_rows(session, article_id) == 0


def test_expired_article_purge_deletes_versions(client, session, record_property):
    record_property("wi", "add-article-versions#1.6")
    headers = _register(client)
    slug, article_id = _trashed_with_version(client, session, headers)
    expired = datetime.now(UTC) - timedelta(days=31)
    session.execute(update(Article).where(Article.id == article_id).values(deleted_at=expired))
    session.commit()

    # Süresi dolan makale bir sonraki okumada kalıcı silinir.
    assert client.get("/api/user/deleted-articles", headers=headers).status_code == 200

    assert _version_rows(session, article_id) == 0


@pytest.mark.parametrize("trashed", [False, True], ids=["live", "trashed"])
def test_account_deletion_deletes_versions(client, session, record_property, trashed):
    record_property("wi", "add-article-versions#1.6")
    headers = _register(client)
    article, _ = _updated_once(client, headers)
    article_id = _article_id(session, article["slug"])
    if trashed:
        assert client.delete(f"/api/articles/{article['slug']}", headers=headers).status_code == 204
    assert _version_rows(session, article_id) == 1

    response = client.request("DELETE", "/api/user", headers=headers, json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _version_rows(session, article_id) == 0
