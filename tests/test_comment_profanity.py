"""Yorumlarda küfür engeli: `contains_profanity` ve yorum ekleme/düzenleme endpoint'leri."""
import pytest

PROFANITY_ERROR = {"errors": {"body": ["contains profanity"]}}
WORDS = [
    "amk", "aq", "amına", "orospu", "piç", "siktir", "sikeyim", "yavşak", "göt", "pezevenk", "ibne",
    "fuck", "fucking", "motherfucker", "shit", "bitch", "asshole", "bastard", "cunt",
]


def _register(client, username="jake"):
    """Kullanıcıyı kaydeder ve `Authorization` header'ını döner."""
    user = {"username": username, "email": f"{username}@jake.jake", "password": "jakejake"}
    response = client.post("/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


def _article(client, headers):
    """Makale oluşturur ve slug'ını döner."""
    article = {"title": "How to train your dragon", "description": "d", "body": "b"}
    response = client.post("/api/articles", headers=headers, json={"article": article})
    assert response.status_code == 201
    return response.json()["article"]["slug"]


def _post(client, headers, slug, body):
    return client.post(f"/api/articles/{slug}/comments", headers=headers, json={"comment": {"body": body}})


def _put(client, headers, slug, comment_id, body):
    path = f"/api/articles/{slug}/comments/{comment_id}"
    return client.put(path, headers=headers, json={"comment": {"body": body}})


def _list(client, slug):
    response = client.get(f"/api/articles/{slug}/comments")
    assert response.status_code == 200
    return response.json()["comments"]


def _setup(client, body="temiz metin"):
    """Kullanıcı, makalesi ve yorumu: `(headers, slug, yorum)`."""
    headers = _register(client)
    slug = _article(client, headers)
    response = _post(client, headers, slug, body)
    assert response.status_code == 201
    return headers, slug, response.json()["comment"]


def _assert_rejected(response):
    assert response.status_code == 422
    assert response.json() == PROFANITY_ERROR


# 1.1: sabit küfür listesi


@pytest.mark.parametrize("word", WORDS)
def test_every_listed_word_is_profanity(record_property, word):
    record_property("wi", "block-comment-profanity#1.1")
    from conduit.services.profanity import contains_profanity

    assert contains_profanity(word) is True
    assert contains_profanity(f"bu {word} burada") is True


# 1.2: kelime eşleştirmesi


@pytest.mark.parametrize(
    "text",
    [
        "SHIT",
        "ShIt",
        "SİKTİR",
        "SIKTIR",
        "Pİç",
        "PİÇ",
        "YAVŞAK",
        "GÖT",
        # Ayrık (NFD) yazılmış harfler: ç, ş, ö ve İ.
        "pic\u0327",
        "yavs\u0327ak",
        "go\u0308t",
        "SI\u0307KTI\u0307R",
    ],
    ids=[
        "upper", "mixed", "dotted-capital-i", "dotless-capital-i", "capital-dotted-i", "upper-cedilla",
        "upper-s-cedilla", "upper-umlaut", "nfd-c", "nfd-s", "nfd-o", "nfd-dotted-capital-i",
    ],
)
def test_matching_ignores_case_and_composition(record_property, text):
    record_property("wi", "block-comment-profanity#1.2")
    from conduit.services.profanity import contains_profanity

    assert contains_profanity(text) is True


@pytest.mark.parametrize(
    "text",
    ["shit!", "SHIT, no", "Piç'in teki", "Piç’in teki", "ne_amk", "well-shit", "temiz\nshit\ttemiz", "(aq)", "shit💩"],
    ids=["exclamation", "comma", "apostrophe", "curly-apostrophe", "underscore", "hyphen", "whitespace",
         "parentheses", "emoji"],
)
def test_non_alphanumeric_characters_split_words(record_property, text):
    record_property("wi", "block-comment-profanity#1.2")
    from conduit.services.profanity import contains_profanity

    assert contains_profanity(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "Scunthorpe'ta sıkıntı yok, got it, nice pic",
        "shitake",
        "shits",
        "bullshit",
        "shit1",
        "2aq",
        "s.h.i.t",
        "f*ck",
        "sh1t",
        "shiiit",
        "temiz metin",
        "!?_ ...",
        "",
    ],
    ids=["look-alikes", "prefix", "inflected", "suffix", "digit-after", "digit-before", "dotted", "masked",
         "leet", "repeated", "clean", "no-words", "empty"],
)
def test_only_a_whole_listed_word_is_profanity(record_property, text):
    record_property("wi", "block-comment-profanity#1.2")
    from conduit.services.profanity import contains_profanity

    assert contains_profanity(text) is False


# 1.3: ekleme ve düzenlemenin ortak `body` doğrulaması


def test_rejected_comment_is_not_created_and_clean_text_is_kept_as_sent(client, record_property):
    record_property("wi", "block-comment-profanity#1.3")
    headers = _register(client)
    slug = _article(client, headers)
    # Büyük harf, ayrık (NFD) harf, kenar boşluğu ve satır sonu olduğu gibi kalmalıdır.
    clean = "  İYİ IŞIK, c\u0327ok gu\u0308zel_Scunthorpe!\nsıkıntı yok  "

    _assert_rejected(_post(client, headers, slug, "This is shit"))
    assert _list(client, slug) == []

    created = _post(client, headers, slug, clean)

    assert created.status_code == 201
    assert created.json()["comment"]["body"] == clean
    assert _list(client, slug) == [created.json()["comment"]]


def test_rejected_edit_leaves_comment_unchanged(client, record_property):
    record_property("wi", "block-comment-profanity#1.3")
    headers, slug, comment = _setup(client)

    _assert_rejected(_put(client, headers, slug, comment["id"], "siktir git"))

    assert _list(client, slug) == [comment]


def test_identity_and_article_are_checked_before_profanity(client, record_property):
    record_property("wi", "block-comment-profanity#1.3")
    headers, slug, comment = _setup(client)

    anonymous_post = _post(client, {}, slug, "shit")
    anonymous_put = _put(client, {}, slug, comment["id"], "shit")
    missing_article_post = _post(client, headers, "no-such-article", "shit")
    missing_article_put = _put(client, headers, "no-such-article", comment["id"], "shit")

    assert anonymous_post.status_code == 401
    assert anonymous_put.status_code == 401
    assert missing_article_post.status_code == 404
    assert missing_article_post.json() == {"errors": {"article": ["not found"]}}
    assert missing_article_put.status_code == 404
    assert missing_article_put.json() == {"errors": {"article": ["not found"]}}
    _assert_rejected(_put(client, headers, slug, comment["id"], "shit"))


def test_comment_and_ownership_are_checked_before_profanity(client, record_property):
    record_property("wi", "block-comment-profanity#1.3")
    headers, slug, comment = _setup(client)
    other = _register(client, "other")

    missing = _put(client, headers, slug, comment["id"] + 1000, "shit")
    forbidden = _put(client, other, slug, comment["id"], "shit")

    assert missing.status_code == 404
    assert missing.json() == {"errors": {"comment": ["not found"]}}
    assert forbidden.status_code == 403
    assert forbidden.json() == {"errors": {"comment": ["forbidden"]}}
    _assert_rejected(_put(client, headers, slug, comment["id"], "shit"))
    assert _list(client, slug) == [comment]


# 1.4: ekleme, düzenleme, büyük harf, noktalama ve yanlış pozitif


@pytest.mark.parametrize("text", ["SİKTİR!", "SHIT, no", "Piç'in teki", "ne_amk"],
                         ids=["upper", "comma", "apostrophe", "underscore"])
def test_add_and_edit_reject_uppercase_and_punctuated_profanity(client, record_property, text):
    record_property("wi", "block-comment-profanity#1.4")
    headers, slug, comment = _setup(client)

    _assert_rejected(_post(client, headers, slug, text))
    _assert_rejected(_put(client, headers, slug, comment["id"], text))
    assert _list(client, slug) == [comment]


def test_look_alike_words_are_accepted_while_profanity_is_rejected(client, record_property):
    record_property("wi", "block-comment-profanity#1.4")
    headers, slug, comment = _setup(client)
    clean = "Scunthorpe'ta sıkıntı yok, got it, nice pic"

    edited = _put(client, headers, slug, comment["id"], clean)

    assert edited.status_code == 200
    assert edited.json()["comment"]["body"] == clean
    _assert_rejected(_put(client, headers, slug, comment["id"], f"{clean}, shit"))
    assert _list(client, slug) == [edited.json()["comment"]]
