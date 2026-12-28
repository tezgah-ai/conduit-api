"""Yorumda `@<username>` ile etiketleme: `mention` bildirimi."""
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, or_, select
from sqlalchemy.orm import aliased

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
LONG_NAME = "u" * 100


def _register(client, username):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    # E-posta username'den üretilmez: username noktalama ve kesme işareti içerebilir.
    user = {"username": username, "email": f"m{secrets.token_hex(8)}@jake.jake", "password": PASSWORD}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers, title="How to train your dragon"):
    article = {"title": title, "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _comment(client, headers, slug, body):
    response = client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})
    assert response.status_code == 201
    assert response.json()["comment"]["body"] == body
    return response.json()["comment"]["id"]


def _setup(client, *names):
    """`writer` ve makalesi, yorum yazan `commenter` ve `names` kullanıcıları: `(writer, commenter, slug, headers)`."""
    writer = _register(client, "writer")
    commenter = _register(client, "commenter")
    headers = {name: _register(client, name) for name in names}
    return writer, commenter, _article(client, writer), headers


def _notifications(connection):
    """Bütün kayıtlar: `(alıcı, eylemi yapan, tür, makale slug'ı, yorum id'si)`."""
    from conduit.models.article import Article
    from conduit.models.notification import Notification
    from conduit.models.user import User

    recipient, actor = aliased(User), aliased(User)
    query = (
        select(recipient.username, actor.username, Notification.type, Article.slug, Notification.comment_id)
        .select_from(Notification)
        .join(recipient, recipient.id == Notification.recipient_id)
        .join(actor, actor.id == Notification.actor_id)
        .outerjoin(Article, Article.id == Notification.article_id)
        .order_by(Notification.id)
    )
    return [tuple(row) for row in connection.execute(query)]


def _mentioned(connection):
    """`mention` bildirimi alanlar, ada göre sıralı; tekrar eden kayıt listede tekrar görünür."""
    return sorted(row[0] for row in _notifications(connection) if row[2] == "mention")


# 1.1: etiket ayrıştırma


@pytest.mark.parametrize(
    "body",
    [
        "@ali bakar mısın",
        "bakar mısın @ali",
        "ilk satır\n@ali",
        "@ali\nikinci satır",
        "ilk satır\r\n@ali\r\nson satır",
        "önce\t@ali\tsonra",
        "(@ali)",
        "selam,@ali",
        "_@ali",
        "@ali.",
        "@ali, bak",
        "@ali?!...",
        "@ali'ye sor",
        "(@ali'nin)!",
    ],
)
def test_mention_is_found_around_whitespace_punctuation_and_suffix(client, connection, record_property, body):
    record_property("wi", "add-comment-mentions#1.1")
    _, commenter, slug, _ = _setup(client, "ali")

    _comment(client, commenter, slug, body)

    assert _mentioned(connection) == ["ali"]


@pytest.mark.parametrize(
    "text",
    [
        "posta@ali",
        "ş@ali",
        "7@ali",
        "@alix",
        "@ali-veli",
        "@a_i",
        "@a%",
        "@ ali",
        "ali",
    ],
)
def test_text_that_is_not_a_mention_of_the_user_is_ignored(client, connection, record_property, text):
    record_property("wi", "add-comment-mentions#1.1")
    _, commenter, slug, _ = _setup(client, "ali", "ayse")

    # `@ayse` etiketlerin işlendiğini gösterir.
    _comment(client, commenter, slug, f"{text} ve @ayse")

    assert _mentioned(connection) == ["ayse"]


@pytest.mark.parametrize(
    ("usernames", "body", "expected"),
    [
        (["john.doe"], "selam @john.doe.", ["john.doe"]),
        (["ali", "ali."], "@ali.", ["ali."]),
        (["ali", "ali."], "@ali..", ["ali."]),
        (["ali", "ali."], "@ali, selam", ["ali"]),
        (["o'neil"], "@o'neil", ["o'neil"]),
        (["o'neil"], "@o'neil'a sor", ["o'neil"]),
        (["ali!"], "(@ali!)", ["ali!"]),
    ],
    ids=["inner-dot", "full-first", "one-by-one", "shorter", "apostrophe", "apostrophe-suffix", "bang"],
)
def test_username_with_punctuation_matches_longest_candidate(
    client, connection, record_property, usernames, body, expected
):
    record_property("wi", "add-comment-mentions#1.1")
    _, commenter, slug, _ = _setup(client, *usernames)

    _comment(client, commenter, slug, body)

    assert _mentioned(connection) == expected


# 1.2: eşleştirme


@pytest.mark.parametrize(
    ("username", "body"),
    [("ali", "@ALI"), ("Ali", "@ali"), ("AliVeli", "@aLiVeLi'ye")],
)
def test_mention_matches_username_ignoring_case(client, connection, record_property, username, body):
    record_property("wi", "add-comment-mentions#1.2")
    _, commenter, slug, _ = _setup(client, username)

    _comment(client, commenter, slug, body)

    assert _mentioned(connection) == [username]


def test_number_of_queries_does_not_grow_with_number_of_candidates(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.2")
    _, commenter, slug, _ = _setup(client, "ali")
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    def count(body):
        statements.clear()
        event.listen(connection, "before_cursor_execute", record)
        try:
            _comment(client, commenter, slug, body)
        finally:
            event.remove(connection, "before_cursor_execute", record)
        return len(statements)

    few = count("@ali @yok")
    many = count("@ali " + " ".join(f"@yok{number}'a, @hic{number}..." for number in range(15)))

    assert _mentioned(connection) == ["ali", "ali"]
    assert many == few


# 1.3: bildirimin yazılması


def test_mentioned_user_gets_mention_notification(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.3")
    _, commenter, slug, users = _setup(client, "ali")

    comment = _comment(client, commenter, slug, "merhaba @ali")

    assert sorted(_notifications(connection)) == [
        ("ali", "commenter", "mention", slug, comment),
        ("writer", "commenter", "comment", slug, comment),
    ]
    body = client.get("/api/notifications", headers=users["ali"]).json()
    assert body["notificationsCount"] == 1
    assert body["unreadCount"] == 1
    (item,) = body["notifications"]
    assert item["type"] == "mention"
    assert item["actor"]["username"] == "commenter"
    assert item["article"] == {"slug": slug, "title": "How to train your dragon"}
    assert item["read"] is False


def test_article_author_can_mention_others(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.3")
    writer, _, slug, _ = _setup(client, "ali")

    comment = _comment(client, writer, slug, "@ali")

    assert _notifications(connection) == [("ali", "writer", "mention", slug, comment)]


def test_comment_author_and_article_author_get_no_mention(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.3")
    _, commenter, slug, _ = _setup(client, "ali")

    comment = _comment(client, commenter, slug, "@COMMENTER @WRITER @writer @ali")

    assert sorted(_notifications(connection)) == [
        ("ali", "commenter", "mention", slug, comment),
        ("writer", "commenter", "comment", slug, comment),
    ]


def test_repeated_mention_gives_one_notification_per_comment(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.3")
    writer, _, slug, _ = _setup(client, "ali")

    first = _comment(client, writer, slug, "@ali @ALI @ali. @ali'ye")
    second = _comment(client, writer, slug, "@ali")

    assert _notifications(connection) == [
        ("ali", "writer", "mention", slug, first),
        ("ali", "writer", "mention", slug, second),
    ]


def test_editing_comment_creates_no_mention(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.3")
    _, commenter, slug, _ = _setup(client, "ali", "ayse")
    comment = _comment(client, commenter, slug, "@ali")

    response = client.put(
        f"/api/articles/{slug}/comments/{comment}", headers=commenter, json={"comment": {"body": "@ali @ayse"}}
    )

    assert response.status_code == 200
    assert _mentioned(connection) == ["ali"]


def test_comment_is_not_saved_when_mention_cannot_be_written(client, connection, record_property):
    """Yorum ve etiket bildirimi aynı transaction'dadır."""
    record_property("wi", "add-comment-mentions#1.3")
    writer, _, slug, _ = _setup(client, "ali")
    failed = []

    class Failure(Exception):
        pass

    def fail(conn, cursor, statement, parameters, context, executemany):
        if "INSERT INTO NOTIFICATIONS" in statement.upper():
            failed.append(True)
            raise Failure

    event.listen(connection, "before_cursor_execute", fail)
    try:
        try:
            response = client.post(f"/api/articles/{slug}/comments", headers=writer, json={"comment": {"body": "@ali"}})
            assert response.status_code >= 500
        except Failure:
            pass
    finally:
        event.remove(connection, "before_cursor_execute", fail)

    assert failed
    assert client.get(f"/api/articles/{slug}/comments").json() == {"comments": []}
    assert _notifications(connection) == []


# 1.4: aynı anda silinen hesap


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.comment import Comment
    from conduit.models.notification import Notification
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Notification).where(or_(Notification.recipient_id.in_(ids), Notification.actor_id.in_(ids))))
        conn.execute(delete(Comment).where(Comment.author_id.in_(ids)))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: `writer` ve makalesi, `ali` ve `ayse`. Sonda silinir."""
    suffix = secrets.token_hex(6)
    data = {name: f"{name}-{suffix}" for name in ("writer", "ali", "ayse")}
    client = TestClient(app)
    try:
        for name in ("writer", "ali", "ayse"):
            data[f"{name}_headers"] = _register(client, data[name])
        data["slug"] = _article(client, data["writer_headers"], f"mention {suffix}")
        yield data
    finally:
        _remove_committed([data["writer"], data["ali"], data["ayse"]])


@contextmanager
def _paused(moment, table):
    """`table` tablosuna ilk `INSERT`i çalıştıran request'i `release` set edilene kadar bekletir."""
    write = f"INSERT INTO {table}".upper()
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


def _interleave(moment, table, first_request, second_request):
    """İlk request yazarken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, table) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"{table} tablosuna yazılmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


@pytest.mark.parametrize("moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"])
@pytest.mark.parametrize("table", ["comments", "notifications"])
@pytest.mark.parametrize(("deleted_name", "kept_name"), [("ali", "ayse"), ("ayse", "ali")], ids=["first", "second"])
def test_mentioned_account_deleted_during_comment_gives_no_server_error(
    committed, record_property, moment, table, deleted_name, kept_name
):
    record_property("wi", "add-comment-mentions#1.4")
    path = f"/api/articles/{committed['slug']}/comments"
    body = f"@{committed['ali']} @{committed['ayse']}"

    # Yorumu makalenin yazarı yazar: yazılan bildirimler yalnızca etiket bildirimleridir.
    written, deleted = _interleave(
        moment,
        table,
        lambda: _call("POST", path, headers=committed["writer_headers"], json={"comment": {"body": body}}),
        lambda: _call(
            "DELETE", "/api/user", headers=committed[f"{deleted_name}_headers"], json={"user": {"password": PASSWORD}}
        ),
    )

    assert deleted.status_code == 204
    assert written.status_code == 201
    assert [comment["body"] for comment in _call("GET", path).json()["comments"]] == [body]
    notified = _call("GET", "/api/notifications", headers=committed[f"{kept_name}_headers"]).json()
    assert [item["type"] for item in notified["notifications"]] == ["mention"]


# 1.5: sınır durumları


@pytest.mark.parametrize(
    "text",
    ["@", "@ @", "@...", "@'", "@" + "a" * 4_000,"@" + LONG_NAME + "u"],
    ids=["only-at", "two-ats", "punctuation", "apostrophe", "very-long", "one-over-max"],
)
def test_empty_or_too_long_candidate_is_accepted_and_ignored(client, connection, record_property, text):
    record_property("wi", "add-comment-mentions#1.5")
    _, commenter, slug, _ = _setup(client, "ayse", LONG_NAME)

    _comment(client, commenter, slug, f"@ayse {text}")

    assert _mentioned(connection) == ["ayse"]


def test_longest_username_followed_by_punctuation_is_mentioned(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.5")
    _, commenter, slug, _ = _setup(client, LONG_NAME)

    _comment(client, commenter, slug, f"@{LONG_NAME}'ye, @{LONG_NAME}.")

    assert _mentioned(connection) == [LONG_NAME]


def test_only_first_ten_users_in_text_order_are_notified(client, connection, record_property):
    """Yorumu yazan, makalenin yazarı, tekrar eden ve eşleşmeyen etiket sınıra girmez."""
    record_property("wi", "add-comment-mentions#1.5")
    names = [f"user{number:02}" for number in range(11)]
    _, commenter, slug, _ = _setup(client, *names)
    # Metindeki sıra kayıt sırasının tersidir.
    in_text = names[::-1]
    mentions = " ".join(f"@{name}" for name in in_text)

    _comment(client, commenter, slug, f"@commenter @writer @yok @{in_text[0]} @{in_text[0].upper()} {mentions}")

    assert _mentioned(connection) == sorted(in_text[:10])


def _unmatched_mentions():
    """Kimseyle eşleşmeyen 700 farklı etiket; aday ad sayıları toplamda 10.000'i aşar, metin yorum sınırına sığar.

    Etiketler tek kelimedir: ad her kesme işaretinde bitebildiği için her etiketin yaklaşık 20 adayı olur.
    """
    return "".join(f"@{number}'" for number in range(100, 800))


def test_candidate_batches_continue_until_end_of_text(record_property):
    record_property("wi", "fix-mention-candidate-limit#1.1")
    from conduit.services.mentions import BATCH_SIZE, find_candidate_batches

    batches = list(find_candidate_batches(f"{_unmatched_mentions()} @ali"))

    assert sum(len(options) for batch in batches for options in batch) > 10_000
    assert batches[-1][-1] == ["ali"]
    # Bir grup `BATCH_SIZE`'ı en çok son etiketin adayları kadar (kullanıcı adı sınırı: 100) aşar.
    assert all(sum(len(options) for options in batch) < BATCH_SIZE + 100 for batch in batches)


def test_ten_user_limit_applies_after_many_unmatched_mentions(client, connection, record_property):
    record_property("wi", "fix-mention-candidate-limit#1.1")
    names = [f"user{number:02}" for number in range(11)]
    _, commenter, slug, _ = _setup(client, *names)
    mentions = " ".join(f"@{name}" for name in names)

    _comment(client, commenter, slug, f"{_unmatched_mentions()} {mentions}")

    assert _mentioned(connection) == names[:10]


def test_mention_after_more_than_ten_thousand_candidates_is_notified(client, connection, record_property):
    record_property("wi", "fix-mention-candidate-limit#1.2")
    _, commenter, slug, users = _setup(client, "ali")

    comment = _comment(client, commenter, slug, f"{_unmatched_mentions()} @ali")

    assert _mentioned(connection) == ["ali"]
    assert ("ali", "commenter", "mention", slug, comment) in _notifications(connection)
    assert client.get("/api/notifications", headers=users["ali"]).json()["notificationsCount"] == 1


def test_deleting_comment_deletes_its_mentions_only(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.5")
    writer, _, slug, _ = _setup(client, "ali", "ayse")
    first = _comment(client, writer, slug, "@ali @ayse")
    second = _comment(client, writer, slug, "@ali")

    assert client.delete(f"/api/articles/{slug}/comments/{first}", headers=writer).status_code == 204

    assert _notifications(connection) == [("ali", "writer", "mention", slug, second)]


def test_deleting_mentioned_account_deletes_its_mentions(client, connection, record_property):
    record_property("wi", "add-comment-mentions#1.5")
    writer, _, slug, users = _setup(client, "ali", "ayse")
    comment = _comment(client, writer, slug, "@ali @ayse")
    assert _mentioned(connection) == ["ali", "ayse"]

    response = client.request("DELETE", "/api/user", headers=users["ali"], json={"user": {"password": PASSWORD}})

    assert response.status_code == 204
    assert _notifications(connection) == [("ayse", "writer", "mention", slug, comment)]
