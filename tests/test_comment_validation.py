"""`comment` nesnesinin doğrulaması."""
import pytest

from conduit.core.errors import ApiError

BLANK = ["can't be blank"]
INVALID = ["is invalid"]


@pytest.mark.parametrize(
    ("comment", "fields"),
    [
        ({"body": "It takes a Jacobian"}, {"body": "It takes a Jacobian"}),
        ({"body": "  iki\nsatır  "}, {"body": "  iki\nsatır  "}),
        ({"body": "x", "author": "y", "id": 7}, {"body": "x"}),
    ],
    ids=["plain", "kept-as-sent", "unknown-fields"],
)
def test_comment_validation_returns_body(record_property, comment, fields):
    record_property("wi", "add-comments#1.2")
    from conduit.services.validation import validate_comment_create

    assert validate_comment_create({"comment": comment}) == fields


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        "x",
        {},
        {"comment": None},
        {"comment": "x"},
        {"comment": {}},
        {"comment": {"body": None}},
        {"comment": {"body": ""}},
    ],
    ids=[
        "none",
        "list",
        "string",
        "no-comment",
        "null-comment",
        "string-comment",
        "empty-comment",
        "null-body",
        "empty-body",
    ],
)
def test_comment_validation_requires_body(record_property, body):
    record_property("wi", "add-comments#1.2")
    from conduit.services.validation import validate_comment_create

    with pytest.raises(ApiError) as raised:
        validate_comment_create(body)

    assert raised.value.status_code == 422
    assert raised.value.errors == {"body": BLANK}


@pytest.mark.parametrize(
    "value",
    [5, 0, False, [], ["x"], {}, "a\x00b", "\ud800"],
    ids=["number", "zero", "false", "empty-list", "list", "object", "nul", "surrogate"],
)
def test_comment_validation_rejects_non_text_body(record_property, value):
    record_property("wi", "add-comments#1.2")
    from conduit.services.validation import validate_comment_create

    with pytest.raises(ApiError) as raised:
        validate_comment_create({"comment": {"body": value}})

    assert raised.value.status_code == 422
    assert raised.value.errors == {"body": INVALID}
