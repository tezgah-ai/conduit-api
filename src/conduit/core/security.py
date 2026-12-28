"""Password hashing (Argon2) ve JWT (HS256)."""
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from conduit.core.config import jwt_secret, password_hash_fast

TOKEN_LIFETIME = timedelta(days=7)
ALGORITHM = "HS256"

_SECRET = jwt_secret()
_hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1) if password_hash_fast() else PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def create_token(user_id: int, now: datetime | None = None) -> str:
    issued_at = now or datetime.now(UTC)
    claims = {"sub": str(user_id), "iat": issued_at, "exp": issued_at + TOKEN_LIFETIME}
    return jwt.encode(claims, _SECRET, algorithm=ALGORITHM)


def decode_token(token: str) -> int | None:
    """Geçerli token'ın kullanıcı id'si; geçersiz ya da süresi dolmuşsa `None`."""
    try:
        claims = jwt.decode(token, _SECRET, algorithms=[ALGORITHM], options={"require": ["sub", "exp"]})
    except jwt.InvalidTokenError:
        return None
    return int(claims["sub"])
