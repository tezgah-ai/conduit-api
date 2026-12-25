"""Kullanıcı modeli ve migration'ı: veritabanının `alembic upgrade head` ile hazırlandığı varsayılır."""
import pytest
from sqlalchemy.exc import IntegrityError


def _user(username: str, email: str):
    from conduit.core.security import hash_password
    from conduit.models.user import User

    return User(username=username, email=email, password_hash=hash_password("jakejake"))


def test_user_is_persisted_with_empty_profile(session, record_property):
    record_property("wi", "add-auth#1.2")
    from conduit.models.user import User

    user = _user("model-user", "model-user@jake.jake")
    session.add(user)
    session.commit()
    user_id = user.id
    session.expire_all()

    stored = session.get(User, user_id)
    assert stored.username == "model-user"
    assert stored.email == "model-user@jake.jake"
    assert stored.bio is None
    assert stored.image is None


@pytest.mark.parametrize(
    ("username", "email"),
    [
        ("unique-user", "other@jake.jake"),
        ("other-user", "unique-user@jake.jake"),
    ],
    ids=["username", "email"],
)
def test_database_rejects_duplicate_username_or_email(session, record_property, username, email):
    record_property("wi", "add-auth#1.2")
    session.add(_user("unique-user", "unique-user@jake.jake"))
    session.commit()

    session.add(_user(username, email))
    with pytest.raises(IntegrityError):
        session.commit()


def test_password_hash_is_salted_and_verifiable(record_property):
    record_property("wi", "add-auth#1.2")
    from conduit.core.security import hash_password, verify_password

    first = hash_password("jakejake")
    second = hash_password("jakejake")

    assert "jakejake" not in first
    assert first != second
    assert verify_password("jakejake", first) is True
    assert verify_password("jakejake", second) is True
    assert verify_password("wrong-password", first) is False
