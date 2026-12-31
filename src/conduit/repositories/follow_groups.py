from dataclasses import dataclass

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.follow import Follow
from conduit.models.follow_group import FollowGroup, FollowGroupMember
from conduit.models.user import User


@dataclass
class Group:
    id: int
    name: str
    # Alfabetik username'ler.
    authors: list[str]


def find(session: Session, user_id: int, group_id: int | None = None) -> list[Group]:
    """Kullanıcının grupları, ilk açılan önce; `group_id` verilirse yalnızca o grup. Tek sorgu."""
    query = (
        select(FollowGroup.id, FollowGroup.name, User.username)
        # Outer join: boş grup da döner; onun satırında `username` boştur.
        .outerjoin(FollowGroupMember, FollowGroupMember.group_id == FollowGroup.id)
        .outerjoin(User, User.id == FollowGroupMember.followed_id)
        .where(FollowGroup.user_id == user_id)
        .order_by(FollowGroup.created_at, FollowGroup.id, User.username)
    )
    if group_id is not None:
        query = query.where(FollowGroup.id == group_id)
    found: dict[int, Group] = {}
    for found_id, name, username in session.execute(query):
        group = found.setdefault(found_id, Group(found_id, name, []))
        if username is not None:
            group.authors.append(username)
    return list(found.values())


def count(session: Session, user_id: int) -> int:
    query = select(func.count()).select_from(FollowGroup).where(FollowGroup.user_id == user_id)
    return session.scalars(query).one()


def add(session: Session, user_id: int, name: str, name_key: str) -> int | None:
    """Yeni grubun `id`si; kullanıcının aynı anahtarlı grubu varsa `None`."""
    query = insert(FollowGroup).values(user_id=user_id, name=name, name_key=name_key).on_conflict_do_nothing()
    group_id = session.scalars(query.returning(FollowGroup.id)).one_or_none()
    session.commit()
    return group_id


def rename(session: Session, user_id: int, group_id: int, name: str, name_key: str) -> None:
    """Grup yoksa bir şey değişmez; anahtar kullanıcının başka grubundaysa `IntegrityError`."""
    query = update(FollowGroup).where(FollowGroup.id == group_id, FollowGroup.user_id == user_id)
    session.execute(query.values(name=name, name_key=name_key))
    session.commit()


def remove(session: Session, user_id: int, group_id: int) -> bool:
    """Grubu siler, üyeliklerini veritabanı siler; kullanıcının böyle bir grubu yoksa `False`."""
    query = delete(FollowGroup).where(FollowGroup.id == group_id, FollowGroup.user_id == user_id)
    removed = session.execute(query.returning(FollowGroup.id)).first() is not None
    session.commit()
    return removed


def lock_follow(session: Session, follower_id: int, followed_id: int) -> bool:
    """Takip kaydını transaction sonuna kadar silinemez yapar; takip yoksa `False`.

    Aynı anda süren takip bırakma beklenir.
    """
    query = select(Follow.followed_id).where(Follow.follower_id == follower_id, Follow.followed_id == followed_id)
    return session.scalars(query.with_for_update(read=True, key_share=True)).one_or_none() is not None


def lock(session: Session, user_id: int, group_id: int) -> bool:
    """Grubu transaction sonuna kadar silinemez yapar; grup yoksa `False`. Aynı anda süren silme beklenir."""
    query = select(FollowGroup.id).where(FollowGroup.id == group_id, FollowGroup.user_id == user_id)
    return session.scalars(query.with_for_update(read=True, key_share=True)).one_or_none() is not None


def add_author(session: Session, group_id: int, follower_id: int, followed_id: int) -> None:
    """Kayıt zaten varsa (aynı anda gelen istek dahil) bir şey değişmez."""
    query = insert(FollowGroupMember).values(group_id=group_id, follower_id=follower_id, followed_id=followed_id)
    session.execute(query.on_conflict_do_nothing())
    session.commit()


def remove_author(session: Session, group_id: int, followed_id: int) -> None:
    """Kayıt yoksa bir şey değişmez."""
    query = delete(FollowGroupMember).where(
        FollowGroupMember.group_id == group_id, FollowGroupMember.followed_id == followed_id
    )
    session.execute(query)
    session.commit()
