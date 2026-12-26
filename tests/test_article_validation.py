"""`article` nesnesinin oluşturma ve kısmi güncelleme doğrulaması."""
import pytest

from conduit.core.errors import ApiError

BLANK = ["can't be blank"]
INVALID = ["is invalid"]
VALID = {"title": "t", "description": "d", "body": "b"}
ALL_BLANK = {"title": BLANK, "description": BLANK, "body": BLANK}


@pytest.mark.parametrize(
    ("article", "fields"),
    [
        (VALID, {**VALID, "tagList": [], "draft": False}),
        ({**VALID, "tagList": []}, {**VALID, "tagList": [], "draft": False}),
        ({**VALID, "tagList": ["b", "a", "b"]}, {**VALID, "tagList": ["b", "a"], "draft": False}),
        ({**VALID, "slug": "x", "author": "y"}, {**VALID, "tagList": [], "draft": False}),
    ],
    ids=["no-tags", "empty-tags", "duplicate-tags", "unknown-fields"],
)
def test_create_validation_returns_fields(record_property, article, fields):
    record_property("wi", "add-articles#1.3")
    from conduit.services.validation import validate_article_create

    assert validate_article_create({"article": article}) == fields


@pytest.mark.parametrize(
    "body",
    [None, [], "x", {}, {"article": None}, {"article": "x"}, {"article": {}}],
    ids=["none", "list", "string", "no-article", "null-article", "string-article", "empty-article"],
)
def test_create_validation_requires_all_fields(record_property, body):
    record_property("wi", "add-articles#1.3")
    from conduit.services.validation import validate_article_create

    with pytest.raises(ApiError) as raised:
        validate_article_create(body)

    assert raised.value.status_code == 422
    assert raised.value.errors == ALL_BLANK


@pytest.mark.parametrize(
    ("article", "errors"),
    [
        ({"title": "", "description": None, "body": 5}, {"title": BLANK, "description": BLANK, "body": INVALID}),
        ({"title": False, "description": ["d"], "body": {}}, {"title": INVALID, "description": INVALID, "body": INVALID}),
        ({**VALID, "tagList": None}, {"tagList": INVALID}),
        ({**VALID, "tagList": "a"}, {"tagList": INVALID}),
        ({**VALID, "tagList": {}}, {"tagList": INVALID}),
        ({**VALID, "tagList": ["a", ""]}, {"tagList": INVALID}),
        ({**VALID, "tagList": ["a", 1]}, {"tagList": INVALID}),
        ({**VALID, "tagList": ["a", None]}, {"tagList": INVALID}),
        ({**VALID, "tagList": [["a"]]}, {"tagList": INVALID}),
    ],
    ids=[
        "blank-and-non-string",
        "non-string",
        "null-tags",
        "string-tags",
        "object-tags",
        "empty-tag",
        "number-tag",
        "null-tag",
        "nested-tag",
    ],
)
def test_create_validation_errors(record_property, article, errors):
    record_property("wi", "add-articles#1.3")
    from conduit.services.validation import validate_article_create

    with pytest.raises(ApiError) as raised:
        validate_article_create({"article": article})

    assert raised.value.status_code == 422
    assert raised.value.errors == errors


@pytest.mark.parametrize(
    ("body", "fields"),
    [
        (None, {}),
        ({"article": {}}, {}),
        ({"article": {"body": "yeni"}}, {"body": "yeni"}),
        ({"article": {"tagList": []}}, {"tagList": []}),
        ({"article": {"tagList": ["b", "a", "b"]}}, {"tagList": ["b", "a"]}),
        ({"article": {"title": "yeni", "slug": "x"}}, {"title": "yeni"}),
    ],
    ids=["none", "empty", "only-body", "empty-tags", "duplicate-tags", "unknown-fields"],
)
def test_update_validation_returns_only_sent_fields(record_property, body, fields):
    record_property("wi", "add-articles#1.3")
    from conduit.services.validation import validate_article_update

    assert validate_article_update(body) == fields


@pytest.mark.parametrize(
    ("article", "errors"),
    [
        ({"body": "yeni", "title": "", "tagList": None}, {"title": BLANK, "tagList": INVALID}),
        ({"title": None, "description": "", "body": None}, ALL_BLANK),
        ({"description": 5, "tagList": [""]}, {"description": INVALID, "tagList": INVALID}),
    ],
    ids=["blank-title-null-tags", "blank", "invalid"],
)
def test_update_validation_errors(record_property, article, errors):
    record_property("wi", "add-articles#1.3")
    from conduit.services.validation import validate_article_update

    with pytest.raises(ApiError) as raised:
        validate_article_update({"article": article})

    assert raised.value.status_code == 422
    assert raised.value.errors == errors
