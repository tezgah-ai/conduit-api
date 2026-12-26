"""Takip service'i: `follow`, `unfollow`, `is_following` ve `followers_count`."""
from sqlalchemy import func, select


def _user(session, username):
    from conduit.models.user import User

    user = User(username=username, email=f"{username}@jake.jake", password_hash="x")
    session.add(user)
    session.commit()
    return user


def _count(session, follower):
    from conduit.models.follow import Follow

    query = select(func.count()).select_from(Follow).where(Follow.follower_id == follower.id)
    return session.scalars(query).one()


def test_follow_applies_only_to_the_follower_and_author(session, record_property):
    record_property("wi", "add-profiles#1.2")
    from conduit.services import follows

    jake, anna, bob = (_user(session, name) for name in ("follow-jake", "follow-anna", "follow-bob"))
    assert follows.is_following(session, jake, anna) is False

    follows.follow(session, jake, anna)

    assert follows.is_following(session, jake, anna) is True
    assert follows.is_following(session, anna, jake) is False
    assert follows.is_following(session, bob, anna) is False
    assert follows.is_following(session, jake, bob) is False


def test_repeated_follow_keeps_a_single_record(session, record_property):
    record_property("wi", "add-profiles#1.2")
    from conduit.services import follows

    jake, anna = _user(session, "follow-jake"), _user(session, "follow-anna")

    follows.follow(session, jake, anna)
    follows.follow(session, jake, anna)

    assert follows.is_following(session, jake, anna) is True
    assert _count(session, jake) == 1


def test_repeated_unfollow_removes_only_that_follow(session, record_property):
    record_property("wi", "add-profiles#1.2")
    from conduit.services import follows

    jake, anna, bob = (_user(session, name) for name in ("follow-jake", "follow-anna", "follow-bob"))
    follows.follow(session, jake, anna)
    follows.follow(session, jake, bob)
    follows.follow(session, bob, anna)

    follows.unfollow(session, jake, anna)
    follows.unfollow(session, jake, anna)

    assert follows.is_following(session, jake, anna) is False
    assert follows.is_following(session, jake, bob) is True
    assert follows.is_following(session, bob, anna) is True


def test_following_oneself_is_not_recorded(session, record_property):
    record_property("wi", "add-profiles#1.2")
    from conduit.services import follows

    jake = _user(session, "follow-jake")

    follows.follow(session, jake, jake)

    assert follows.is_following(session, jake, jake) is False
    assert _count(session, jake) == 0


def test_followers_count_counts_only_followers_of_that_user(session, record_property):
    record_property("wi", "add-follower-count#1.1")
    from conduit.services import follows

    jake, anna, bob = (_user(session, name) for name in ("follow-jake", "follow-anna", "follow-bob"))
    assert follows.followers_count(session, anna) == 0

    follows.follow(session, jake, anna)
    follows.follow(session, jake, anna)
    follows.follow(session, bob, anna)
    follows.follow(session, anna, bob)

    assert follows.followers_count(session, anna) == 2
    assert follows.followers_count(session, bob) == 1
    assert follows.followers_count(session, jake) == 0

    follows.unfollow(session, jake, anna)
    follows.unfollow(session, jake, anna)

    assert follows.followers_count(session, anna) == 1
