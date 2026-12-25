"""Takip modeli ve migration'ı: veritabanının `alembic upgrade head` ile hazırlandığı varsayılır."""
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError


def _user_id(session, username):
    from conduit.models.user import User

    user = User(username=username, email=f"{username}@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user.id


def _pairs(session, ids):
    from conduit.models.follow import Follow

    query = select(Follow).where(Follow.follower_id.in_(ids))
    return sorted((follow.follower_id, follow.followed_id) for follow in session.scalars(query))


def test_follow_is_persisted_per_direction_and_pair(session, record_property):
    record_property("wi", "add-profiles#1.1")
    from conduit.models.follow import Follow

    jake, anna, bob = (_user_id(session, name) for name in ("follow-jake", "follow-anna", "follow-bob"))
    pairs = [(jake, anna), (anna, jake), (jake, bob), (bob, anna)]
    session.add_all([Follow(follower_id=follower, followed_id=followed) for follower, followed in pairs])
    session.commit()
    session.expunge_all()

    assert _pairs(session, [jake, anna, bob]) == sorted(pairs)


def test_database_rejects_duplicate_follow(session, record_property):
    record_property("wi", "add-profiles#1.1")
    from conduit.models.follow import Follow

    jake, anna = _user_id(session, "follow-jake"), _user_id(session, "follow-anna")
    session.add(Follow(follower_id=jake, followed_id=anna))
    session.commit()
    session.expunge_all()
    session.add(Follow(follower_id=jake, followed_id=anna))

    with pytest.raises(IntegrityError):
        session.commit()
