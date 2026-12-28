"""Yorumlarda küfür engeli: `contains_profanity`, `visible_text` ve yorum ekleme/düzenleme endpoint'leri."""
import time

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


# add-comment-formatting 1.1: yorum metninin ekranda okunan hali


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("**bir** __iki__ *üç* _dört_", "bir iki üç dört"),
        ("[belge](https://example.com/docs) burada", "belge burada"),
        ("[**kalın** bağ](https://example.com)", "kalın bağ"),
        ("[tıkla](javascript:window.__xss=1) ve [bak](data:text/html,x)", "tıkla ve bak"),
        ("![kedi](https://example.com/kedi.png)", "!kedi"),
        (r"\*yıldız\* \_çizgi\_", "*yıldız* _çizgi_"),
        ("2 * 3 * 4, **yarım, www.example.com, notlar.md", "2 * 3 * 4, **yarım, www.example.com, notlar.md"),
    ],
    ids=["emphasis", "link", "emphasis-in-link", "unsafe-links", "image", "escapes", "unmatched"],
)
def test_visible_text_is_what_the_comment_reads_as(record_property, text, expected):
    record_property("wi", "add-comment-formatting#1.1")
    from conduit.services.comment_text import visible_text

    assert visible_text(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("<b>x</b>", "<b>x</b>"),
        ('<img src="x" onerror="window.__xss = 1">', '<img src="x" onerror="window.__xss = 1">'),
        ("&amp; &#42;", "&amp; &#42;"),
        ("<https://example.com>", "<https://example.com>"),
        ("`kod`", "`kod`"),
        ("`**kalın**`", "`kalın`"),
        ("# Başlık", "# Başlık"),
        ("- madde", "- madde"),
        ("> alıntı", "> alıntı"),
        ("~~çizik~~", "~~çizik~~"),
    ],
    ids=["html", "html-image", "entity", "autolink", "code", "emphasis-in-backticks", "heading", "list", "quote",
         "strikethrough"],
)
def test_visible_text_keeps_other_markdown_as_written(record_property, text, expected):
    record_property("wi", "add-comment-formatting#1.1")
    from conduit.services.comment_text import visible_text

    assert visible_text(text) == expected


@pytest.mark.parametrize("text", ["sh\nit", "sh  \nit", "sh\\\nit", "sh\n\nit"],
                         ids=["soft-break", "hard-break", "backslash-break", "blank-line"])
def test_line_breaks_keep_words_apart(record_property, text):
    record_property("wi", "add-comment-formatting#1.1")
    from conduit.services.comment_text import visible_text
    from conduit.services.profanity import contains_profanity

    assert visible_text(text).split() == ["sh", "it"]
    assert contains_profanity(text) is False


# add-comment-formatting 1.2: yazılan metin ve okunan hal


@pytest.mark.parametrize(
    "text",
    [
        "sh**it**",
        "sh__it__",
        "s*h*i*t",
        "s_h_i_t",
        "SİK_TİR",
        r"sh\*it",
        r"sh\_it",
        "sh[it](https://example.com)",
        "[**sh**](https://example.com)it",
        "sh[it](javascript:window.__xss=1)",
        "bu p**iç** burada",
    ],
    ids=["strong", "underscore-strong", "single-stars", "single-underscores", "dotted-capital-i", "escaped-star",
         "escaped-underscore", "link", "emphasis-in-link", "unsafe-link", "in-sentence"],
)
def test_profanity_split_by_formatting_is_found(record_property, text):
    record_property("wi", "add-comment-formatting#1.2")
    from conduit.services.profanity import contains_profanity

    assert contains_profanity(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "*shit*",
        "ne_amk",
        "[temiz](https://example.com/shit)",
        '[temiz](https://example.com "shit")',
        "![temiz](shit)",
    ],
    ids=["emphasized", "underscore", "link-address", "link-title", "image-address"],
)
def test_profanity_in_written_text_is_still_found(record_property, text):
    record_property("wi", "add-comment-formatting#1.2")
    from conduit.services.profanity import contains_profanity

    assert contains_profanity(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "f*ck",
        "s.h.i.t",
        "sh1t",
        "sh ** it",
        "**Güzel** _yazı_, sh ** it, dosya_adi_son",
    ],
    ids=["masked", "dotted", "leet", "spaced", "formatted-clean"],
)
def test_text_that_does_not_read_as_a_listed_word_is_accepted(record_property, text):
    record_property("wi", "add-comment-formatting#1.2")
    from conduit.services.profanity import contains_profanity

    assert contains_profanity(text) is False


# add-comment-formatting 1.3: ekleme ve düzenleme endpoint'leri


@pytest.mark.parametrize(
    "text",
    [
        "sh**it**",
        "sh__it__",
        r"sh\*it",
        r"sh\_it",
        "sh[it](https://example.com)",
        "[**sh**](https://example.com)it",
    ],
    ids=["strong", "underscore-strong", "escaped-star", "escaped-underscore", "link", "emphasis-in-link"],
)
def test_add_and_edit_reject_profanity_split_by_formatting(client, record_property, text):
    record_property("wi", "add-comment-formatting#1.3")
    headers, slug, comment = _setup(client)

    _assert_rejected(_post(client, headers, slug, text))
    _assert_rejected(_put(client, headers, slug, comment["id"], text))
    assert _list(client, slug) == [comment]


def test_formatted_clean_comment_is_stored_as_sent(client, record_property):
    record_property("wi", "add-comment-formatting#1.3")
    text = r"**Güzel** _yazı_, sh ** it, f*ck, s.h.i.t, \*yıldız\*, [belge](https://example.com/docs)"

    _, slug, comment = _setup(client, text)

    assert comment["body"] == text
    assert _list(client, slug) == [comment]


@pytest.mark.parametrize(
    "text",
    [
        "**" * 10_000,
        "**a " * 5_000,
        "*a_ " * 5_000 + "b** " * 5_000,
        "[" * 10_000,
        "[a](" * 3_000,
        "[a](b " * 3_000,
        '[a](b "' * 2_000,
        "[" * 5_000 + "a" + "](b)" * 5_000,
    ],
    ids=["stars", "openers", "mixed-delimiters", "brackets", "half-links", "unclosed-links", "unclosed-titles",
         "nested-links"],
)
def test_long_comment_with_repeated_markup_is_saved_quickly(client, record_property, text):
    record_property("wi", "add-comment-formatting#1.3")
    headers = _register(client)
    slug = _article(client, headers)
    started = time.monotonic()

    response = _post(client, headers, slug, text)

    # Sınır geniştir: yalnızca isteği kilitleyen (ör. üstel ya da çok yavaş karesel) işlemeyi yakalar.
    assert time.monotonic() - started < 10
    assert response.status_code == 201
    assert response.json()["comment"]["body"] == text
