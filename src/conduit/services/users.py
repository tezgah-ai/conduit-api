from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conduit.core.errors import ApiError
from conduit.core.security import decode_token, hash_password, verify_password
from conduit.models.user import User
from conduit.repositories import articles, password_resets, users
from conduit.services.validation import require_user_fields, validate_user_update

TAKEN = "has already been taken"


def _reject_taken(session: Session, username: str | None, email: str | None, own_id: int | None = None) -> None:
    """Değer başka bir kullanıcıdaysa 409 üretir; `None` değer ve `own_id` kullanıcısı sayılmaz."""
    errors: dict[str, list[str]] = {}
    if username is not None:
        owner = users.get_by_username_ignoring_case(session, username)
        if owner is not None and owner.id != own_id:
            errors["username"] = [TAKEN]
    if email is not None:
        owner = users.get_by_email(session, email)
        if owner is not None and owner.id != own_id:
            errors["email"] = [TAKEN]
    if errors:
        raise ApiError(409, errors)


def register(session: Session, body: Any) -> User:
    fields = require_user_fields(body, ("username", "email", "password"))
    _reject_taken(session, fields["username"], fields["email"])
    user = User(
        username=fields["username"],
        email=fields["email"],
        password_hash=hash_password(fields["password"]),
    )
    try:
        users.add(session, user)
    except IntegrityError:
        # Aynı anda gelen başka bir kayıt, kontrol ile insert arasında değeri almış olabilir.
        session.rollback()
        _reject_taken(session, fields["username"], fields["email"])
        raise
    return user


def update(session: Session, user: User, body: Any) -> User:
    """Yalnızca gönderilen alanları değiştirir; reddedilen istek hiçbir alanı değiştirmez."""
    fields = validate_user_update(body)
    username, email = fields.get("username"), fields.get("email")
    # Rollback `user` nesnesini expire eder; id önceden alınır.
    user_id = user.id
    _reject_taken(session, username, email, user_id)
    # Yayın zamanı geçmiş makalenin bildirimi eski tercihe göre oluşur.
    if any(field.startswith("notify_") for field in fields):
        articles.publish_due(session)
    password = fields.pop("password", None)
    # Şifre ya da e-posta değişirse daha önce verilmiş yenileme bağlantıları geçersizleşir.
    revoke_resets = password is not None or (email is not None and email != user.email)
    if password is not None:
        user.password_hash = hash_password(password)
    for field, value in fields.items():
        setattr(user, field, value)
    try:
        if revoke_resets:
            # Önce kullanıcı satırı yazılır: kilit sırası önce kullanıcı, sonra token'dır.
            session.flush()
            password_resets.delete_for_user(session, user_id)
        users.save(session)
    except IntegrityError:
        # Aynı anda gelen başka bir istek, kontrol ile update arasında değeri almış olabilir.
        session.rollback()
        _reject_taken(session, username, email, user_id)
        raise
    return user


def log_in(session: Session, body: Any) -> User:
    # Uzunluk sınırı kayıt ve güncelleme içindir.
    fields = require_user_fields(body, ("email", "password"), limit_length=False)
    user = users.get_by_email(session, fields["email"])
    if user is None or not verify_password(fields["password"], user.password_hash):
        raise ApiError(401, {"credentials": ["invalid"]})
    return user


def delete(session: Session, user: User, body: Any) -> None:
    """Şifre doğruysa hesabı ve hesaba bağlı bütün kayıtları kalıcı olarak siler."""
    # Uzunluk sınırı kayıt ve güncelleme içindir.
    fields = require_user_fields(body, ("password",), limit_length=False)
    if not verify_password(fields["password"], user.password_hash):
        raise ApiError(422, {"password": ["is invalid"]})
    if not users.delete_with_content(session, user.id):
        # Aynı anda gelen başka bir istek hesabı sildi.
        raise ApiError(401, {"token": ["is invalid"]})


def authenticate(session: Session, authorization: str | None) -> User:
    """`Authorization: Token <jwt>` header'ının sahibi olan kullanıcı."""
    scheme, _, token = (authorization or "").partition(" ")
    if scheme != "Token" or not token:
        raise ApiError(401, {"token": ["is missing"]})
    user_id = decode_token(token)
    user = None if user_id is None else users.get_by_id(session, user_id)
    if user is None:
        raise ApiError(401, {"token": ["is invalid"]})
    return user


def identify(session: Session, authorization: str | None) -> User | None:
    """Oturum istemeyen okumalar için: geçerli token'ın sahibi; header yoksa ya da geçersizse `None`."""
    try:
        return authenticate(session, authorization)
    except ApiError:
        return None


def get_by_username(session: Session, username: str) -> User:
    """Profili istenen kullanıcı; yoksa 404."""
    # NUL karakteri veritabanına sorulamaz; böyle bir kullanıcı zaten yoktur.
    user = None if "\x00" in username else users.get_by_username(session, username)
    if user is None:
        raise ApiError(404, {"profile": ["not found"]})
    return user
