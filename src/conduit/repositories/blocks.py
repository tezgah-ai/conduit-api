from sqlalchemy import and_, delete, exists, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from conduit.models.block import Block


def add(session: Session, blocker_id: int, blocked_id: int) -> None:
    """Kayıt zaten varsa bir şey değişmez. Commit etmez: takipler aynı transaction'da kaldırılır."""
    session.execute(insert(Block).values(blocker_id=blocker_id, blocked_id=blocked_id).on_conflict_do_nothing())


def remove(session: Session, blocker_id: int, blocked_id: int) -> None:
    """Commit etmez."""
    session.execute(delete(Block).where(Block.blocker_id == blocker_id, Block.blocked_id == blocked_id))


def save(session: Session) -> None:
    session.commit()


def is_blocking(session: Session, blocker_id: int, blocked_id: int) -> bool:
    query = select(exists().where(Block.blocker_id == blocker_id, Block.blocked_id == blocked_id))
    return session.scalars(query).one()


def exists_between(session: Session, first_id: int, second_id: int) -> bool:
    """İki kullanıcıdan biri ötekini engelliyorsa `True`."""
    query = select(
        exists().where(
            or_(
                and_(Block.blocker_id == first_id, Block.blocked_id == second_id),
                and_(Block.blocker_id == second_id, Block.blocked_id == first_id),
            )
        )
    )
    return session.scalars(query).one()


def blockers_among(session: Session, blocked_id: int, user_ids: set[int]) -> set[int]:
    """`user_ids` içinden `blocked_id` kullanıcısını engelleyenler; tek sorgu."""
    query = select(Block.blocker_id).where(Block.blocked_id == blocked_id, Block.blocker_id.in_(user_ids))
    return set(session.scalars(query))
