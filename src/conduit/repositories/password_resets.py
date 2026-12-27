"""Reset token sorguları.

Token yazan ve tüketen transaction önce kullanıcı satırını kilitler: aynı hesabın istekleri sıraya girer ve
kilit sırası (önce kullanıcı, sonra token) hesap silmeyle aynı kalır.
"""
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from conduit.models.password_reset import PasswordResetToken
from conduit.models.user import User


def replace_for_email(session: Session, email: str, token_hash: str, expires_at: datetime) -> str | None:
    """E-postanın sahibine yeni token yazıp öncekileri siler; kayıtlı adresi döner, sahip yoksa `None`.

    Kilit beklenirken e-posta değişmişse ya da hesap silinmişse sorgu satır döndürmez.
    """
    query = select(User.id, User.email).where(func.lower(User.email) == func.lower(email))
    owner = session.execute(query.with_for_update(key_share=True)).one_or_none()
    if owner is None:
        return None
    delete_for_user(session, owner.id)
    session.add(PasswordResetToken(token_hash=token_hash, user_id=owner.id, expires_at=expires_at))
    session.commit()
    return owner.email


def find_user_id(session: Session, token_hash: str, now: datetime) -> int | None:
    """Süresi dolmamış token'ın sahibi."""
    query = select(PasswordResetToken.user_id).where(
        PasswordResetToken.token_hash == token_hash, PasswordResetToken.expires_at > now
    )
    return session.scalars(query).one_or_none()


def consume(session: Session, user_id: int, token_hash: str, password_hash: str, now: datetime) -> bool:
    """Token'ı silip şifreyi tek transaction'da değiştirir; token artık geçerli değilse `False`."""
    session.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    used = session.execute(
        delete(PasswordResetToken)
        .where(PasswordResetToken.token_hash == token_hash, PasswordResetToken.expires_at > now)
        .returning(PasswordResetToken.user_id)
    ).one_or_none()
    if used is None:
        session.rollback()
        return False
    session.execute(update(User).where(User.id == user_id).values(password_hash=password_hash))
    session.commit()
    return True


def delete_for_user(session: Session, user_id: int) -> None:
    """Commit etmez; çağıranın transaction'ında çalışır."""
    session.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user_id))
