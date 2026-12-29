"""Ankete aynı anda gelen istekler sunucu hatası ve tutarsız oy oluşturmaz."""
import re
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select

from conduit.core.database import get_engine
from conduit.main import app

PASSWORD = "jakejake"
ARTICLE_NOT_FOUND = {"errors": {"article": ["not found"]}}
POLL_NOT_FOUND = {"errors": {"poll": ["not found"]}}
HAS_VOTES = {"errors": {"poll": ["has votes"]}}
ALREADY_VOTED = {"errors": {"poll": ["already voted"]}}
TOKEN_INVALID = {"errors": {"token": ["is invalid"]}}
# `before`: yazma henüz yapılmamıştır. `after`: yazılmış ama commit edilmemiştir.
MOMENTS = pytest.mark.parametrize(
    "moment", ["before_cursor_execute", "after_cursor_execute"], ids=["before", "after"]
)


def _call(method, path, **kwargs):
    """Her request kendi veritabanı bağlantısını kullanır; sunucu hatası status olarak döner."""
    return TestClient(app, raise_server_exceptions=False).request(method, path, **kwargs)


def _register(username):
    user = {"username": username, "email": f"{username}@jake.jake", "password": PASSWORD}
    response = _call("POST", "/api/users", json={"user": user})
    assert response.status_code == 201
    return {"Authorization": f"Token {response.json()['user']['token']}"}


@pytest.fixture
def committed():
    """Gerçekten commit edilen veri: bir yazar, bir okuyucu ve bir makale. Sonda silinir."""
    suffix = secrets.token_hex(6)
    usernames = (f"polls-w-{suffix}", f"polls-r-{suffix}")
    try:
        data = {"writer": _register(usernames[0]), "reader": _register(usernames[1])}
        article = {"title": f"polls {suffix}", "description": "d", "body": "b"}
        response = _call("POST", "/api/articles", headers=data["writer"], json={"article": article})
        assert response.status_code == 201
        data["slug"] = response.json()["article"]["slug"]
        yield data
    finally:
        _remove_committed(usernames)


def _remove_committed(usernames):
    from conduit.models.article import Article
    from conduit.models.user import User

    with get_engine().begin() as conn:
        ids = list(conn.scalars(select(User.id).where(User.username.in_(usernames))))
        conn.execute(delete(Article).where(Article.author_id.in_(ids)))
        conn.execute(delete(User).where(User.id.in_(ids)))


@contextmanager
def _paused(moment, write):
    """`write` ifadesini (örnek: `INSERT INTO t`) ilk çalıştıran request'i `release` set edilene kadar bekletir."""
    pattern = re.compile(rf"\b{write}\b", re.IGNORECASE)
    reached, release = threading.Event(), threading.Event()
    lock = threading.Lock()

    def pause(conn, cursor, statement, parameters, context, executemany):
        if not pattern.search(statement):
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


def _interleave(moment, write, first_request, second_request):
    """İlk request `write` ifadesindeyken ikincisini başlatır; iki response'u döner.

    İkinci request ilkinin kilidini bekleyebilir; bu yüzden ilk request en geç bir saniye sonra devam eder.
    """
    with ThreadPoolExecutor(max_workers=2) as pool:
        with _paused(moment, write) as (reached, release):
            first = pool.submit(first_request)
            while not reached.is_set() and not first.done():
                reached.wait(0.05)
            assert reached.is_set(), f"`{write}` çalışmadı: {first.result().status_code}"
            second = pool.submit(second_request)
            wait([second], timeout=1)
            release.set()
            return first.result(timeout=30), second.result(timeout=30)


def _url(data):
    return f"/api/articles/{data['slug']}/poll"


def _put_request(data, question="Hangisi?", options=("Go", "Rust")):
    body = {"poll": {"question": question, "options": list(options)}}
    return lambda: _call("PUT", _url(data), headers=data["writer"], json=body)


def _new_poll(data):
    response = _put_request(data)()
    assert response.status_code == 200
    return [option["id"] for option in response.json()["poll"]["options"]]


def _vote_request(data, option_id):
    body = {"vote": {"optionId": option_id}}
    return lambda: _call("POST", f"{_url(data)}/vote", headers=data["reader"], json=body)


def _remove_request(data):
    return lambda: _call("DELETE", _url(data), headers=data["writer"])


def _delete_account_request(data, who):
    return lambda: _call("DELETE", "/api/user", headers=data[who], json={"user": {"password": PASSWORD}})


def _read(data):
    """Yazarın gördüğü anket."""
    response = _call("GET", _url(data), headers=data["writer"])
    assert response.status_code == 200
    return response.json()["poll"]


def _vote_insert():
    from conduit.models.poll import PollVote

    return f"INSERT INTO {PollVote.__tablename__}"


def _option_insert():
    from conduit.models.poll import PollOption

    return f"INSERT INTO {PollOption.__tablename__}"


def _poll_delete():
    from conduit.models.poll import Poll

    return f"DELETE FROM {Poll.__tablename__}"


def _vote_count():
    """Bu testin ankette bıraktığı oyları da kapsayan bütün oy kayıtları."""
    from conduit.models.poll import Poll, PollVote

    with get_engine().connect() as conn:
        return tuple(conn.execute(select(func.count()).select_from(model)).scalar_one() for model in (Poll, PollVote))


@MOMENTS
@pytest.mark.parametrize("other_option", [False, True], ids=["same-option", "other-option"])
def test_concurrent_votes_of_one_user_give_200_and_403(committed, record_property, moment, other_option):
    record_property("wi", "add-article-polls#1.4")
    first_id, second_id = _new_poll(committed)

    responses = _interleave(
        moment,
        _vote_insert(),
        _vote_request(committed, first_id),
        _vote_request(committed, second_id if other_option else first_id),
    )

    assert sorted(response.status_code for response in responses) == [200, 403]
    accepted, refused = sorted(responses, key=lambda response: response.status_code)
    assert refused.json() == ALREADY_VOTED
    poll = _read(committed)
    assert poll["totalVotes"] == 1
    percents = {option["id"]: option["percent"] for option in poll["options"]}
    assert percents[accepted.json()["poll"]["votedOptionId"]] == 100


@MOMENTS
def test_concurrent_first_puts_both_succeed_with_one_poll(committed, record_property, moment):
    record_property("wi", "add-article-polls#1.4")

    responses = _interleave(moment, _option_insert(), _put_request(committed), _put_request(committed))

    assert [response.status_code for response in responses] == [200, 200]
    assert [option["text"] for option in _read(committed)["options"]] == ["Go", "Rust"]


@MOMENTS
def test_poll_changed_while_the_first_vote_is_written_stays_consistent(committed, record_property, moment):
    record_property("wi", "add-article-polls#1.4")
    option_id = _new_poll(committed)[0]

    vote, change = _interleave(
        moment, _vote_insert(), _vote_request(committed, option_id), _put_request(committed, "Yeni?", ("C", "D"))
    )

    assert (vote.status_code, change.status_code) in ((200, 403), (422, 200))
    poll = _read(committed)
    if vote.status_code == 200:
        assert change.json() == HAS_VOTES
        assert (poll["question"], poll["totalVotes"]) == ("Hangisi?", 1)
    else:
        assert (poll["question"], poll["totalVotes"]) == ("Yeni?", 0)


@MOMENTS
def test_vote_while_the_poll_is_changed_stays_consistent(committed, record_property, moment):
    record_property("wi", "add-article-polls#1.4")
    option_id = _new_poll(committed)[0]

    change, vote = _interleave(
        moment, _option_insert(), _put_request(committed, "Yeni?", ("C", "D")), _vote_request(committed, option_id)
    )

    assert (change.status_code, vote.status_code) in ((200, 422), (403, 200))
    poll = _read(committed)
    if vote.status_code == 200:
        assert change.json() == HAS_VOTES
        assert (poll["question"], poll["totalVotes"]) == ("Hangisi?", 1)
    else:
        assert (poll["question"], poll["totalVotes"]) == ("Yeni?", 0)


@MOMENTS
def test_poll_removed_while_the_first_vote_is_written_stays_consistent(committed, record_property, moment):
    record_property("wi", "add-article-polls#1.4")
    option_id = _new_poll(committed)[0]

    vote, removal = _interleave(moment, _vote_insert(), _vote_request(committed, option_id), _remove_request(committed))

    assert (vote.status_code, removal.status_code) in ((200, 403), (404, 204))
    if vote.status_code == 200:
        assert removal.json() == HAS_VOTES
        assert _read(committed)["totalVotes"] == 1
    else:
        assert vote.json() == POLL_NOT_FOUND
        assert _read(committed) is None


@MOMENTS
def test_vote_while_the_poll_is_removed_stays_consistent(committed, record_property, moment):
    record_property("wi", "add-article-polls#1.4")
    option_id = _new_poll(committed)[0]

    removal, vote = _interleave(moment, _poll_delete(), _remove_request(committed), _vote_request(committed, option_id))

    assert (removal.status_code, vote.status_code) in ((204, 404), (403, 200))
    if vote.status_code == 200:
        assert removal.json() == HAS_VOTES
        assert _read(committed)["totalVotes"] == 1
    else:
        assert vote.json() == POLL_NOT_FOUND
        assert _read(committed) is None


@MOMENTS
def test_article_deleted_while_voting_gives_no_server_error(committed, record_property, moment):
    record_property("wi", "add-article-polls#1.4")
    option_id = _new_poll(committed)[0]
    path = f"/api/articles/{committed['slug']}"

    vote, deletion = _interleave(
        moment,
        _vote_insert(),
        _vote_request(committed, option_id),
        lambda: _call("DELETE", path, headers=committed["writer"]),
    )

    assert deletion.status_code == 204
    assert vote.status_code in (200, 404)
    restore = f"/api/user/deleted-articles/{committed['slug']}/restore"
    assert _call("POST", restore, headers=committed["writer"]).status_code == 200
    assert _read(committed)["totalVotes"] == (1 if vote.status_code == 200 else 0)


@MOMENTS
@pytest.mark.parametrize("who", ["writer", "reader"], ids=["author", "voter"])
def test_account_deleted_while_voting_gives_no_server_error(committed, record_property, moment, who):
    record_property("wi", "add-article-polls#1.4")
    option_id = _new_poll(committed)[0]
    polls_before, votes_before = _vote_count()

    vote, deletion = _interleave(
        moment, _vote_insert(), _vote_request(committed, option_id), _delete_account_request(committed, who)
    )

    assert deletion.status_code == 204
    assert vote.status_code in ((200, 404) if who == "writer" else (200, 401))
    if who == "writer":
        assert _vote_count() == (polls_before - 1, votes_before)
    else:
        assert _read(committed)["totalVotes"] == 0


@pytest.mark.parametrize(
    ("who", "status", "expected"),
    [("writer", 404, ARTICLE_NOT_FOUND), ("reader", 401, TOKEN_INVALID)],
    ids=["author", "voter"],
)
def test_vote_during_an_account_deletion_is_refused(committed, record_property, who, status, expected):
    record_property("wi", "add-article-polls#1.4")
    option_id = _new_poll(committed)[0]

    deletion, vote = _interleave(
        "after_cursor_execute",
        "DELETE FROM users",
        _delete_account_request(committed, who),
        _vote_request(committed, option_id),
    )

    assert deletion.status_code == 204
    assert (vote.status_code, vote.json()) == (status, expected)
